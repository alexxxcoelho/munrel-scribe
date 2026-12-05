# -*- coding: utf-8 -*-
"""Evaluation absolue d'un build par Jev, avec score, portes et cas durs.

Usage : jev_eval.py <candidat.jsonl> <sortie.jsonl> [--lang fr|en] [--mine <cas_durs.jsonl>]

Un seul jeu de sorties suffit ici : on ne compare pas deux builds, on juge
chacune des sorties sur `raw` (le `dirty` d'origine) avec le pack absolu, puis
on applique les portes calibrees de la langue (jev_score.seuils).

Ecrit le detail par cas, et imprime une synthese + UNE ligne JSON en derniere
ligne de stdout, comme le reste de la chaine.

Avec `--mine`, les cas qui echouent une porte ou partent en revue sont ecrits a
part : c'est la matiere a relire (et a corriger) qui alimentera le tour suivant,
plutot que de relire ce qui va deja bien.
"""
import argparse
import collections
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                 # RACINE / PROMPTS / TRAVAIL
import jev
import jev_score

QUESTIONS_NIVEAU = ("negation_inverted", "invented_content", "information_lost")


def _pack(lang):
    nom = "absolute.json" if lang == "fr" else "absolute_en.json"
    with open(os.path.join(chemins.PROMPTS, "jev", nom), encoding="utf-8") as f:
        return json.load(f)["questions"]


def charger(chemin):
    with open(chemin, encoding="utf-8") as f:
        return {r["id"]: r for r in (json.loads(l) for l in f)}


def juger(t, questions, lang):
    i, r = t
    etat = {"language": lang, "control": r.get("control", ""),
            "raw": r.get("dirty", ""), "candidate": r.get("out", "")}
    try:
        rep = jev.evaluate(etat, questions, session_id="eval-%s" % lang)
        return i, r, rep, None
    except Exception as e:
        return i, r, None, str(e)[:150]


def synthese(resultats, lang):
    """L'agregation, pure : score moyen, portes franchies, acceptation."""
    scores, sens = [], []
    rejets = collections.Counter()
    revue = collections.Counter()
    niveaux = collections.defaultdict(list)
    accepte = erreurs = 0
    for i, r, rep, err in resultats:
        if err or rep is None:
            erreurs += 1
            continue
        res = jev_score.resume(rep, lang=lang)
        scores.append(res["score"])
        sens.append(jev_score.p_sens(rep))
        accepte += 1 if res["accepte_auto"] else 0
        for q in res["rejets"]:
            rejets[q] += 1
        for q in res["revue"]:
            revue[q] += 1
        for q in QUESTIONS_NIVEAU:
            niveaux[q].append(jev_score.p_noul(rep, q))
    n = len(scores)
    return {
        "cas": len(resultats), "juges": n, "erreurs": erreurs,
        "accepte_auto": accepte,
        "accepte_pct": round(100.0 * accepte / n, 1) if n else None,
        "score_moyen": round(sum(scores) / n, 3) if n else None,
        "sens_moyen": round(sum(sens) / n, 3) if n else None,
        "rejets": dict(rejets), "revue": dict(revue),
        "niveaux_moyens": {q: round(sum(v) / len(v), 3) for q, v in niveaux.items() if v},
    }


def cas_durs(resultats, lang):
    """Les sorties a relire : porte franchie, revue, ou score bas."""
    durs = []
    for i, r, rep, err in resultats:
        if err or rep is None:
            durs.append({"id": i, "erreur": err})
            continue
        res = jev_score.resume(rep, lang=lang)
        if res["rejets"] or res["revue"] or res["score"] < 0.5:
            durs.append({"id": i, "control": r.get("control", ""),
                         "raw": r.get("dirty", ""), "candidate": r.get("out", ""),
                         "score": round(res["score"], 3),
                         "rejets": res["rejets"], "revue": res["revue"]})
    return durs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("candidat")
    ap.add_argument("sortie")
    ap.add_argument("--lang", default=chemins.LANG, choices=("fr", "en"))
    ap.add_argument("--mine", default=None, help="ecrire les cas durs dans ce fichier")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    questions = _pack(args.lang)
    cas = charger(args.candidat)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        resultats = list(ex.map(lambda t: juger(t, questions, args.lang),
                                sorted(cas.items())))

    detail = []
    for i, r, rep, err in resultats:
        ligne = {"id": i}
        if err or rep is None:
            ligne["erreur"] = err
        else:
            res = jev_score.resume(rep, lang=args.lang)
            ligne.update({"score": round(res["score"], 3),
                          "qualite": round(res["qualite"], 3),
                          "penalite": round(res["penalite"], 3),
                          "rejets": res["rejets"], "revue": res["revue"],
                          "accepte_auto": res["accepte_auto"],
                          "model": rep.get("model")})
        detail.append(ligne)
    with open(args.sortie, "w", encoding="utf-8") as f:
        for d in detail:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    s = synthese(resultats, args.lang)
    print("Eval Jev | %s | %d cas | accepte_auto %s%% | score moyen %s | erreurs %d"
          % (args.lang, s["cas"], s["accepte_pct"], s["score_moyen"], s["erreurs"]))
    if s["rejets"]:
        print("  portes franchies : %s" % ", ".join(
            "%s x%d" % (q, n) for q, n in sorted(s["rejets"].items())))
    if s["revue"]:
        print("  en revue (confiance basse) : %s" % ", ".join(
            "%s x%d" % (q, n) for q, n in sorted(s["revue"].items())))
    if args.mine:
        durs = cas_durs(resultats, args.lang)
        with open(args.mine, "w", encoding="utf-8") as f:
            for d in durs:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        print("  cas durs : %d -> %s" % (len(durs), args.mine))
        s["cas_durs"] = len(durs)
    print(json.dumps(s, ensure_ascii=False))


if __name__ == "__main__":
    main()
