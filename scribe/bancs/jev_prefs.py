# -*- coding: utf-8 -*-
"""Paires de preference (DPO/ORPO) construites par Jev.

Usage : jev_prefs.py <entree.jsonl> <sortie.jsonl> --candidats a.jsonl b.jsonl ... [--lang fr|en]

`entree.jsonl` porte le `dirty` (la dictee brute) et le `control`. Chaque
`--candidats` est un jeu de sorties (un build). Pour un meme brut, on juge tous
les candidats avec le pack absolu, on ecarte ceux qui franchissent une porte,
et on retient :

    chosen   = meilleur score parmi ceux qui passent les portes
    rejected = le moins bon de tous (porte franchie ou non)

La paire polluee (un candidat qui hallucine) est donc ecartee du cote « chosen »
quoi qu'en dise son score : on n'apprend pas a preferer une invention bien
ecrite. C'est le garde-fou contre le reward hacking du juge.

Sortie JSONL :
    {"id", "prompt", "control", "chosen", "rejected",
     "meta": {"lang", "jev_model", "scores": {...}}}
"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                 # RACINE / PROMPTS / TRAVAIL
import jev
import jev_score


def _pack(lang):
    nom = "absolute.json" if lang == "fr" else "absolute_en.json"
    with open(os.path.join(chemins.PROMPTS, "jev", nom), encoding="utf-8") as f:
        return json.load(f)["questions"]


def charger(chemin):
    with open(chemin, encoding="utf-8") as f:
        return {r["id"]: r for r in (json.loads(l) for l in f)}


def choisir(notes):
    """notes = [(nom, score, passe_portes)] ; rend (chosen, rejected) ou None.

    Regles, dans l'ordre :
      - il faut au moins DEUX candidats et au moins UN qui passe les portes ;
      - `chosen` est le meilleur score PARMI CEUX QUI PASSENT (une porte prime
        sur le score : un texte qui invente ne gagne pas parce qu'il est joli) ;
      - `rejected` est le moins bon de tous, `chosen` excepte ;
      - on ecarte le cas ou les deux passent avec le meme score (ambigu).

    Pure, donc testable : la decision ne depend pas de Jev, seulement du tri.
    """
    if len(notes) < 2:
        return None
    passes = [n for n in notes if n[2]]
    if not passes:
        return None
    chosen = max(passes, key=lambda n: n[1])
    autres = [n for n in notes if n[0] != chosen[0]]
    rejected = min(autres, key=lambda n: n[1])
    if rejected[2] and rejected[1] == chosen[1]:
        return None                      # deux sorties sures a egalite : ambigu
    return chosen, rejected


def juger(tache, questions, lang):
    cid, entree, sorties = tache
    notes = {}
    for nom, r in sorties.items():
        etat = {"language": lang, "control": entree.get("control", ""),
                "raw": entree.get("dirty", ""), "candidate": r.get("out", "")}
        try:
            rep = jev.evaluate(etat, questions, session_id="prefs-%s" % lang)
            res = jev_score.resume(rep, lang=lang)
            notes[nom] = (res["score"], res["accepte_auto"], rep.get("model"))
        except Exception:
            continue
    return cid, entree, notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("entree")
    ap.add_argument("sortie")
    ap.add_argument("--candidats", nargs="+", required=True)
    ap.add_argument("--lang", default=chemins.LANG, choices=("fr", "en"))
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    questions = _pack(args.lang)
    entree = charger(args.entree)
    candidats = {os.path.basename(p): charger(p) for p in args.candidats}
    ids = sorted(set(entree) & set.intersection(
        *[set(c) for c in candidats.values()])) if candidats else []

    taches = [(i, entree[i], {nom: c[i] for nom, c in candidats.items()})
              for i in ids]
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        resultats = list(ex.map(lambda t: juger(t, questions, args.lang), taches))

    paires, modeles = [], set()
    for cid, e, notes in resultats:
        if not notes:
            continue
        liste = [(nom, sc, ok) for nom, (sc, ok, _) in notes.items()]
        choix = choisir(liste)
        if not choix:
            continue
        (nom_c, sc_c, _), (nom_r, sc_r, _) = choix
        modeles.update(m for (_, _, m) in notes.values() if m)
        paires.append({
            "id": cid, "prompt": e.get("dirty", ""), "control": e.get("control", ""),
            "chosen": candidats[nom_c][cid].get("out", ""),
            "rejected": candidats[nom_r][cid].get("out", ""),
            "meta": {"lang": args.lang, "candidats": {n: round(s, 3) for n, s, _ in liste},
                     "chosen_source": nom_c, "rejected_source": nom_r},
        })

    with open(args.sortie, "w", encoding="utf-8") as f:
        for p in paires:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    print("Prefs Jev | %s | %d cas | %d paires | modeles %s"
          % (args.lang, len(resultats), len(paires), ", ".join(sorted(modeles))))
    print(json.dumps({"lang": args.lang, "cas": len(resultats),
                      "paires": len(paires), "modeles": sorted(modeles)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
