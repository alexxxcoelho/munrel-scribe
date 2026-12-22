# -*- coding: utf-8 -*-
"""Fidelite : restaurer l'ecrit SANS toucher au sens — negations orales,
« non » qui n'est pas a supprimer, signatures recopiees telles quelles.

LES TROUS QUE CE FICHIER BOUCHE (cas reels, round « donnees reelles »,
2026-12-21 ; aucun ne casse sur le modele publie)

    oral o14  je dirais pas que c'est mauvais mais c'est pas ce qu'on avait demandé
      voxpopuli_fr -> Je ne dirais pas que c'est mauvais mais ce qu'on avait demandé.
                      La seconde negation a disparu : le SENS EST INVERSE.
    oral o6   ... le budget il est pas validé
      voxpopuli_fr -> ... le budget ne est pas validé.
    oral o1   ouais non mais j'aime bien ce quartier ...
      tout         -> Oui, j'aime bien ce quartier ...      (le « non » a saute)
    email e1  ... cordialement jean
      tout         -> Cordialement, / Jeannette             (prenom invente)

Les paires reelles montrent une parole ou « pas » arrive sans « ne », mais le
corpus n'a AUCUNE paire courte et nette qui dise : on ajoute « ne », on ne
retire JAMAIS « pas / plus / jamais / rien ». Quant aux signatures, gen_forme.py
n'en tire que parmi 20 prenoms : « Jean » n'y est pas, et le modele complete
vers un prenom qu'il connait.

TROIS FAMILLES
  negation   une ou deux propositions a negation orale (« c'est pas »,
             « j'ai pas », « y a pas »...) -> « ne » restaure, chaque
             « pas/plus/jamais/rien » garde. Une proposition positive vient
             souvent s'y opposer (« j'ai pas dit X j'ai dit Y ») : le modele doit
             voir qu'on ne negative pas tout.
  non        « ouais non mais », « non mais », « non » de reponse : le « non »
             reste. Seul le « non non » begaye se reduit (cas o7).
  signature  courriel dicte, signature tiree d'une liste LARGE (prenoms courts,
             composes, rares, prenom + nom) : recopiee lettre pour lettre.

Usage : gen_fidelite.py [n=2000] [sortie.jsonl]
"""
import collections
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chemins                 # RACINE / PROMPTS / TRAVAIL — voir scribe/chemins.py
from gen_itn import HESITATIONS

SP = chemins.TRAVAIL
SEED = 20261222
CTRL = "[Styling: semi-formal] [Structure: prose] [Context: %s] [Lang: fr]"

# ── negation ────────────────────────────────────────────────────────────────
# (oral, ecrit, categorie du complement). Le complement est tire a part pour
# que la meme negation se voie sur beaucoup de phrases differentes.
NEG = [
    ("c'est pas {}", "ce n'est pas {}", "adj"),
    ("c'était pas {}", "ce n'était pas {}", "adj"),
    ("c'est jamais {}", "ce n'est jamais {}", "adj"),
    ("c'est plus {}", "ce n'est plus {}", "adj"),
    ("il est pas {}", "il n'est pas {}", "adj"),
    ("j'ai pas {}", "je n'ai pas {}", "pp"),
    ("on a pas {}", "on n'a pas {}", "pp"),
    ("ils ont pas {}", "ils n'ont pas {}", "pp"),
    ("j'ai jamais {}", "je n'ai jamais {}", "pp"),
    ("je sais pas {}", "je ne sais pas {}", "q"),
    ("j'sais pas {}", "je ne sais pas {}", "q"),
    ("on sait pas {}", "on ne sait pas {}", "q"),
    ("y a pas {}", "il n'y a pas {}", "n"),
    ("il y a pas {}", "il n'y a pas {}", "n"),
    ("il y a plus {}", "il n'y a plus {}", "n"),
    ("je pense pas {}", "je ne pense pas {}", "que"),
    ("je crois pas {}", "je ne crois pas {}", "que"),
    ("je dirais pas que {}", "je ne dirais pas que {}", "prop"),
    ("il veut pas {}", "il ne veut pas {}", "inf"),
    ("elle peut pas {}", "elle ne peut pas {}", "inf"),
    ("on peut plus {}", "on ne peut plus {}", "inf"),
    ("je vais pas {}", "je ne vais pas {}", "inf"),
    ("ça sert à rien de {}", "ça ne sert à rien de {}", "inf"),
]
POS = [
    ("c'est {}", "c'est {}", "adj"),
    ("j'ai {}", "j'ai {}", "pp"),
    ("on a {}", "on a {}", "pp"),
    ("je pense {}", "je pense {}", "que"),
    ("il faut {}", "il faut {}", "inf"),
]
COMPL = {
    "adj": ["facile", "mauvais", "prêt", "validé", "urgent", "grave", "possible",
            "ce qu'on avait demandé", "la bonne version", "le bon fichier", "si simple",
            "très clair", "trop cher"],
    "pp": ["reçu le devis", "eu de nouvelles depuis lundi", "vu ton message",
           "fini le rapport", "validé la maquette", "compris la question",
           "pu joindre le client", "signé le contrat", "relu l'annexe"],
    "q": ["s'il viendra", "si c'est prêt", "où est le dossier", "quand ils livrent",
          "qui s'en occupe", "si on garde la date"],
    "n": ["de place", "de réunion demain", "de souci", "assez de temps", "de réponse",
          "de budget pour ça", "de solution simple"],
    "que": ["que ce soit prêt", "que ce soit grave", "qu'ils acceptent",
            "que ça suffise", "que ce soit le bon moment"],
    "prop": ["c'est mauvais", "c'est raté", "c'est trop cher", "c'est inutile",
             "c'est une mauvaise idée"],
    "inf": ["venir demain", "signer ce soir", "changer la date", "attendre plus longtemps",
            "le faire seul", "relancer le client", "tout refaire"],
}
LIEN = [("mais", ", mais"), ("par contre", ", par contre"), ("et puis", ", et puis")]


def prop(rng, banque):
    oral, ecrit, cat = rng.choice(banque)
    c = rng.choice(COMPL[cat])
    return oral.format(c), ecrit.format(c)


def maj(s):
    return s[0].upper() + s[1:]


def gen_negation(rng):
    forme = rng.choices(["une", "deux", "contraste", "dit"], weights=[30, 30, 25, 15])[0]
    if forme == "une":
        o, e = prop(rng, NEG)
        return o, maj(e) + "."
    if forme == "dit":
        # « j'ai pas dit X j'ai dit Y » : la seconde proposition reste positive.
        a, b = rng.sample(COMPL["adj"][:7], 2)
        tps = rng.choice(["c'était", "c'est"])
        return ("j'ai pas dit que %s %s j'ai dit que %s %s" % (tps, a, tps, b),
                "Je n'ai pas dit que %s %s, j'ai dit que %s %s." % (tps, a, tps, b))
    lien_o, lien_e = rng.choice(LIEN)
    o1, e1 = prop(rng, NEG)
    o2, e2 = prop(rng, NEG if forme == "deux" else POS)
    if forme == "contraste" and rng.random() < 0.5:
        (o1, e1), (o2, e2) = (o2, e2), (o1, e1)
    return "%s %s %s" % (o1, lien_o, o2), "%s%s %s." % (maj(e1), lien_e, e2)


# ── non ─────────────────────────────────────────────────────────────────────

def gen_non(rng):
    o, e = prop(rng, NEG + POS)
    forme = rng.choice(["ouais_non_mais", "non_mais", "non", "non_non"])
    if forme == "ouais_non_mais":
        return "ouais non mais %s" % o, "Oui, non, mais %s." % e
    if forme == "non_mais":
        return "non mais %s" % o, "Non, mais %s." % e
    if forme == "non":
        return "non %s" % o, "Non, %s." % e
    return "non non %s" % o, "Non, %s." % e


# ── signature ───────────────────────────────────────────────────────────────
PRENOMS = [
    # courts : ceux qu'un modele « complete » vers un prenom plus long
    "Jean", "Paul", "Luc", "Marc", "Anne", "Léa", "Léo", "Noé", "Éva", "Zoé", "Max",
    "Tom", "Inès", "Ali", "Yann", "Lou", "Jade", "Rémi", "Elsa", "Axel",
    # composes
    "Jean-Marc", "Marie-Claire", "Jean-Pierre", "Anne-Sophie", "Pierre-Yves",
    # moins frequents
    "Gaëlle", "Loïc", "Soizic", "Maëlys", "Yannick", "Ruben", "Malik", "Aïcha",
    "Gwenaël", "Ophélie", "Bastien", "Clémence", "Firmin", "Nadège", "Thibault",
    "Solène", "Ronan", "Mehdi", "Aurore", "Hervé", "Joëlle", "Kévin", "Brigitte",
]
NOMS = ["Martin", "Bernard", "Durand", "Petit", "Leroy", "Moreau", "Fournier",
        "Girard", "Lambert", "Bonnet", "Rousseau", "Nguyen", "Le Goff", "Kerbrat"]
DEST = ["Marie", "Thomas", "à tous", "Madame Durand", "Monsieur Petit", "Sophie",
        "l'équipe", "Julien", "Camille"]
CORPS = [
    "je te confirme qu'on se retrouve mardi pour relire le contrat",
    "je reviens vers toi au sujet de la proposition",
    "merci pour ton retour sur la maquette",
    "le dossier est prêt et je te l'envoie ce soir",
    "peux-tu me renvoyer la dernière version du devis",
    "la réunion de lundi est décalée à mardi",
    "je n'ai pas encore reçu la facture",
    "je te laisse regarder et me dire ce que tu en penses",
]
FORMULES = ["cordialement", "bien à vous", "merci", "bonne journée", "à bientôt",
            "bien cordialement"]


def gen_signature(rng):
    nom = rng.choice(PRENOMS)
    if rng.random() < 0.3:
        nom = "%s %s" % (nom, rng.choice(NOMS))
    dest = rng.choice(DEST)
    corps = rng.choice(CORPS)
    # on ne tutoie pas « Madame Durand » : le corps suit le registre du salut
    while dest.startswith(("Madame", "Monsieur")) and ("te " in corps or "toi" in corps
                                                       or "ton " in corps or "-tu" in corps):
        corps = rng.choice(CORPS)
    formule = rng.choice(FORMULES)
    point = " ?" if corps.startswith("peux-tu") else "."   # espace avant « ? », comme tout le corpus
    sale = "bonjour %s %s %s %s" % (dest.lower(), corps, formule, nom.lower())
    propre = "Bonjour %s,\n\n%s%s\n\n%s,\n%s" % (dest, maj(corps), point, maj(formule), nom)
    return sale, propre


FAMILLES = [
    ("negation", gen_negation, 50, "general"),
    ("non", gen_non, 15, "general"),
    ("signature", gen_signature, 35, "email"),
]


def main():
    n_total = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(SP, "pairs_fidelite.jsonl")
    rng = random.Random(SEED)
    noms, poids = [f[0] for f in FAMILLES], [f[2] for f in FAMILLES]
    fns = {f[0]: (f[1], f[3]) for f in FAMILLES}
    seen, rows, stats, tries = set(), [], collections.Counter(), 0
    while len(rows) < n_total and tries < n_total * 40:
        tries += 1
        fam = rng.choices(noms, weights=poids)[0]
        fn, ctx = fns[fam]
        dirty, clean = fn(rng)
        if fam != "signature" and rng.random() < 0.2:
            h = rng.choice(HESITATIONS)
            if h:
                dirty = h + dirty
        if dirty in seen:
            continue
        seen.add(dirty)
        stats[fam] += 1
        rows.append({"id": "fid-%05d" % len(rows), "file": "fid-%s" % fam,
                     "source": "fidelite", "lang": "fr", "held_out": False,
                     "styling": "semi-formal", "structure": "prose", "context": ctx,
                     "control": CTRL % ctx, "dirty": dirty, "clean": clean})
    par_fam = collections.defaultdict(list)
    for r in rows:
        par_fam[r["file"]].append(r)
    for fam, group in par_fam.items():
        for r in rng.sample(group, max(1, int(len(group) * 0.08))):
            r["held_out"] = True
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("paires fidelite : %d  (%d tentatives)" % (len(rows), tries))
    for fam, _, _, _ in FAMILLES:
        print("%-10s %6d %5.1f%%" % (fam, stats[fam], 100.0 * stats[fam] / max(1, len(rows))))
    print("tenues a l'ecart : %d" % sum(1 for r in rows if r["held_out"]))
    print("-> %s" % out)


if __name__ == "__main__":
    main()
