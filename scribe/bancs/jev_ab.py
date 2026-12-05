# -*- coding: utf-8 -*-
"""A/B Jev : deux jeux de sorties juges a l'aveugle, avec controles.

Usage : jev_ab.py <base.jsonl> <candidat.jsonl> <verdicts.jsonl> [--lang fr|en]
Ecrit les verdicts, et imprime UNE ligne JSON de synthese sur la derniere ligne
de stdout — meme contrat que `ab_eval.py`, que la chaine de nuit lit.

TROIS PASSES PAR CAS
  PRINCIPAL  A/B tires au sort : on ne laisse pas un juge prendre l'habitude
             de voir le candidat en B.
  MIROIR     le meme cas, A et B inverses. Le gagnant, ramene a « tuned » et
             « base », doit rester le MEME. C'est la verite terrain qui ne
             depend d'aucun arbitre : un juge qui devine plutot qu'il ne lit
             se contredit au miroir.
  EGALITE    A = B, sortie identique. La seule reponse defendable est
             « egalite ». Meme logique : on ne demande pas au juge de bien
             juger, on lui demande de LIRE.

Le gagnant n'est pas un comptage dur : Jev rend une distribution sur
{A, B, egalite}. On rapporte le gagnant par argmax ET la masse moyenne donnee
au candidat (`p_tuned_moyen`). La masse survit aux cas ou l'argmax est serre.
"""
import argparse
import collections
import json
import math
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                 # RACINE / PROMPTS / TRAVAIL
import jev

SEED = 20260902
QUESTIONS = ("meaning", "hallucination", "information_loss", "over_editing",
             "obedience", "overall")


def _pack(lang):
    nom = "ab.json" if lang == "fr" else "ab_en.json"
    with open(os.path.join(chemins.PROMPTS, "jev", nom), encoding="utf-8") as f:
        return json.load(f)["questions"]


def _charger(chemin, champ="out"):
    with open(chemin, encoding="utf-8") as f:
        return {r["id"]: r for r in (json.loads(l) for l in f)}


def cle_miroir(key):
    """La cle d'une passe miroir : les positions A et B sont echangees.

    Sans ce retournement, la cle decrit le mauvais emplacement et une victoire
    du base au miroir se lit comme une victoire du candidat. Le test le prend.
    """
    return {"A": key["B"], "B": key["A"]}


def _gagnant(entree):
    """« tuned », « base » ou « egalite », par argmax sur `overall`."""
    if entree.get("erreur"):
        return "erreur"
    p = entree["rep"]["answers"]["overall"]["probabilities"]
    opt = max(p, key=p.get) if p else "tie"
    return entree["key"].get(opt, "egalite") if opt in ("A", "B") else "egalite"


def _p_tuned(entree):
    p = entree["rep"]["answers"]["overall"].get("probabilities") or {}
    return sum(v for s, v in p.items() if entree["key"].get(s) == "tuned")


def synthese(cas):
    """L'agregation, pure : prend la liste des passes, rend le resume."""
    par_id = collections.defaultdict(dict)
    for c in cas:
        par_id[c["id"]][c["genre"]] = c

    gagnant = collections.Counter()
    masse, par_q = [], collections.defaultdict(collections.Counter)
    miroir_n = miroir_ok = egal_n = egal_ok = erreurs = 0
    for cid in sorted(par_id):
        passes = par_id[cid]
        p1 = passes.get("principal")
        if not p1 or p1.get("erreur"):
            erreurs += 1
            continue
        w1 = _gagnant(p1)
        gagnant[w1] += 1
        masse.append(_p_tuned(p1))
        for qid in QUESTIONS:
            a = p1["rep"]["answers"].get(qid)
            if a and a.get("type") == "choice":
                opt = a.get("choice")
                par_q[qid][p1["key"].get(opt, "egalite")
                           if opt in ("A", "B") else "egalite"] += 1
        p2 = passes.get("miroir")
        if p2 and not p2.get("erreur"):
            miroir_n += 1
            miroir_ok += (_gagnant(p2) == w1)
        pe = passes.get("egalite")
        if pe and not pe.get("erreur"):
            egal_n += 1
            egal_ok += (_gagnant(pe) == "egalite")

    t, b = gagnant["tuned"], gagnant["base"]
    denom = math.sqrt(t + b) if t + b else 0.0
    return {
        "cases": len(par_id), "tuned": t, "base": b,
        "egalite": gagnant["egalite"], "erreurs": erreurs,
        "p_tuned_moyen": (sum(masse) / len(masse)) if masse else None,
        "z": ((t - b) / denom) if denom else 0.0,
        "miroir": {"n": miroir_n, "ok": miroir_ok},
        "egalite_forcee": {"n": egal_n, "ok": egal_ok},
        "par_question": {q: dict(v) for q, v in par_q.items()},
    }


def _pct(ok, n):
    return round(100.0 * ok / n, 1) if n else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("candidat")
    ap.add_argument("verdicts")
    ap.add_argument("--lang", default=chemins.LANG, choices=("fr", "en"))
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--sans-controles", action="store_true",
                    help="passes principale et miroir seulement (pas d'egalite forcee)")
    args = ap.parse_args()

    questions = _pack(args.lang)
    base = _charger(args.base)
    cand = _charger(args.candidat)
    ids = sorted(set(base) & set(cand))
    rng = random.Random(SEED)

    taches = []
    for i in ids:
        swap = rng.random() < 0.5
        key = {"A": "tuned" if swap else "base", "B": "base" if swap else "tuned"}
        a = cand[i]["out"] if swap else base[i]["out"]
        b = base[i]["out"] if swap else cand[i]["out"]
        taches.append((i, "principal", key, a, b))
        taches.append((i, "miroir", cle_miroir(key), b, a))
        if not args.sans_controles:
            taches.append((i, "egalite", key, cand[i]["out"], cand[i]["out"]))

    def jouer(t):
        i, genre, key, a, b = t
        etat = {"language": args.lang, "control": base[i].get("control", ""),
                "raw": base[i].get("dirty", ""), "candidate_a": a,
                "candidate_b": b}
        entree = {"id": i, "genre": genre, "key": key}
        try:
            rep = jev.evaluate(etat, questions, session_id="ab-%s" % args.lang)
            entree["rep"] = rep
        except Exception as e:
            entree["erreur"] = str(e)[:150]
        return entree

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        cas = list(ex.map(jouer, taches))

    with open(args.verdicts, "w", encoding="utf-8") as f:
        for c in cas:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    s = synthese(cas)
    print("A/B Jev | %d cas | tuned %d / base %d / egalite %d | z=%.2f"
          % (s["cases"], s["tuned"], s["base"], s["egalite"], s["z"]))
    print("  miroir %s/%s (%s%%) | egalite forcee %s/%s (%s%%) | erreurs %d"
          % (s["miroir"]["ok"], s["miroir"]["n"], _pct(s["miroir"]["ok"], s["miroir"]["n"]),
             s["egalite_forcee"]["ok"], s["egalite_forcee"]["n"],
             _pct(s["egalite_forcee"]["ok"], s["egalite_forcee"]["n"]), s["erreurs"]))
    if s["p_tuned_moyen"] is not None:
        print("  masse moyenne donnee au candidat : %.3f" % s["p_tuned_moyen"])
    print(json.dumps(s, ensure_ascii=False))


if __name__ == "__main__":
    main()
