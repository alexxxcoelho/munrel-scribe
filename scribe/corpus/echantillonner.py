# -*- coding: utf-8 -*-
"""Tire N unites d'une source, AVANT l'ASR : `<source>_unit_jobs_ech.jsonl`.

Premier essai du round « donnees reelles » (decision d'Alex, 2026-12-04) :
100 000 unites en tout, entrainement local, puis on juge si ca vaut la peine
d'aller plus loin. Les petites sources passent entieres ; ESLO et VoxPopuli
`train` (fr, en) sont echantillonnees ici. `scripts/chaine_source.sh` prend ce
fichier a la place des jobs complets des qu'il existe.

Tirage uniforme sur les unites, graine fixe : la mise de cote par session
(`held_out`) est deja dans les references, un echantillon uniforme en garde
la meme proportion (~10 %), assez pour le jeu A/B de 40.

  python scribe/corpus/echantillonner.py <dossier> <source> <n>
"""
import json, os, random, sys

SEED = 20261204


def main():
    dossier, source, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
    src = os.path.join(dossier, "%s_unit_jobs.jsonl" % source)
    lignes = open(src, encoding="utf-8").readlines()
    choisies = sorted(random.Random(SEED).sample(range(len(lignes)), min(n, len(lignes))))
    dst = os.path.join(dossier, "%s_unit_jobs_ech.jsonl" % source)
    with open(dst, "w", encoding="utf-8") as f:
        for i in choisies:
            f.write(lignes[i])
    print("%s : %d / %d -> %s" % (source, len(choisies), len(lignes), dst))


if __name__ == "__main__":
    main()
