# -*- coding: utf-8 -*-
"""Heures RELATIVES : « moins le quart », « moins dix », « midi et quart »,
et deux heures dans la meme phrase.

LE TROU QUE CE FICHIER BOUCHE (round « donnees reelles », 2026-12-21)
Cas reel `regr r7`, sur les quatre modeles entraines ce jour-la :

    SALE    deux heures et demie et cinq heures moins le quart
    ATTENDU 2h30 et 4h45.
    OBTENU  2h30 et 5h45.            (combi4-nombres, tout)
            1h45 et 5h45.            (voxpopuli_fr)

Le modele publie laissait la phrase en lettres : non converti, mais JUSTE.
Les nouveaux convertissent, et se trompent d'heure. Une heure fausse qui a
l'air juste est le pire defaut d'un outil de dictee.

gen_itn.py montre bien « X heures moins le quart -> (X-1)h45 », mais :
  - une seule heure par phrase, jamais deux (le cas r7 en a deux, de formes
    differentes) ;
  - rien pour « moins dix / moins cinq / moins vingt / moins vingt-cinq » ;
  - rien pour « midi et quart », « midi moins le quart », « minuit et demie » ;
  - les paires reelles (ESLO, TCOF) traitent « moins le quart » de trois
    facons : laisse tel quel, converti selon le contexte (« cinq heures moins
    le quart » -> 16h45 a l'ecole), ou converti tout court. Le signal
    synthetique doit donc etre net et frequent.

LA REGLE, ET RIEN QU'ELLE
  X heures moins le quart   -> (X-1)h45      jamais Xh45
  X heures moins N          -> (X-1)h(60-N)
  midi / minuit + forme     -> 12h.. / 0h..  (midi moins le quart -> 11h45)
On ne devine JAMAIS le matin ou l'apres-midi : « cinq heures moins le quart »
s'ecrit 4h45. Le passage a 16h45 n'est defendable qu'avec un contexte que le
generateur ne fabrique pas, donc il n'apparait pas ici.

« une heure moins le quart » est exclu : a l'oral c'est 12h45, ecrire 0h45
apprendrait une valeur fausse, et 12h45 une regle cachee.

CONTRE-EXEMPLES (20 %)
Les memes mots sans heure a calculer : « un quart d'heure », « trois quarts
d'heure », « une demi-heure », « au moins », « à moins que ». Sortie = entree
(a l'hesitation pres). Un jeu qui ne montre que des conversions apprend a
convertir tout ce qui contient « quart » ou « moins » — exactement l'invention
qu'on combat.

Usage : gen_heures.py [n=2000] [sortie.jsonl]
"""
import collections
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chemins                 # RACINE / PROMPTS / TRAVAIL — voir scribe/chemins.py
from gen_itn import mot, HESITATIONS, PORTEUSES_HEURE   # une seule source pour les nombres en lettres

SP = chemins.TRAVAIL
SEED = 20261221
CONTROL = "[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]"

MOINS = [(15, "le quart"), (10, "dix"), (5, "cinq"), (20, "vingt"), (25, "vingt-cinq")]


def heures_parle(h):
    return "une heure" if h == 1 else "%s heures" % mot(h)


def tirer_h(rng):
    """Heure « pleine » de reference : 2 a 12 surtout (l'oral courant), parfois
    13 a 23 (« dix-huit heures moins le quart » existe aussi)."""
    return rng.randint(2, 12) if rng.random() < 0.8 else rng.randint(13, 23)


def heure_relative(rng, formes=("moins", "moins", "midi", "demie", "quart", "minutes", "pile")):
    """Une heure parlee et son ecriture. Les formes « moins » pesent double :
    ce sont elles qui cassent."""
    forme = rng.choice(formes)
    if forme == "moins":
        h = tirer_h(rng)
        n, dit = rng.choices(MOINS, weights=[50, 20, 12, 10, 8])[0]
        return "%s moins %s" % (heures_parle(h), dit), "%dh%02d" % (h - 1, 60 - n)
    if forme == "midi":
        base, val = rng.choice([("midi", 12), ("midi", 12), ("minuit", 0)])
        suite = rng.choice(["et quart", "et demie", "moins le quart", "moins dix",
                            "dix", "vingt", "cinq"])
        if suite == "et quart":
            return "%s et quart" % base, "%dh15" % val
        if suite == "et demie":
            return "%s et demie" % base, "%dh30" % val
        if suite.startswith("moins"):
            n = 15 if suite == "moins le quart" else 10
            return "%s %s" % (base, suite), "%dh%02d" % ((val - 1) % 24, 60 - n)
        n = {"dix": 10, "vingt": 20, "cinq": 5}[suite]
        return "%s %s" % (base, suite), "%dh%02d" % (val, n)
    h = tirer_h(rng)
    if forme == "demie":
        return "%s et demie" % heures_parle(h), "%dh30" % h
    if forme == "quart":
        return "%s et quart" % heures_parle(h), "%dh15" % h
    if forme == "minutes":
        mn = rng.choice([5, 10, 20, 25, 35, 40, 50])
        return "%s %s" % (heures_parle(h), mot(mn)), "%dh%02d" % (h, mn)
    return heures_parle(h), "%dh" % h


def gen_moins(rng):
    p, e = heure_relative(rng, formes=("moins",))
    porteuse = rng.choice(PORTEUSES_HEURE)
    return porteuse.format(p), porteuse.format(e)


def gen_midi(rng):
    p, e = heure_relative(rng, formes=("midi",))
    porteuse = rng.choice(PORTEUSES_HEURE)
    return porteuse.format(p), porteuse.format(e)


DEUX = [
    ("entre {} et {}", "Entre {} et {}."),
    ("c'est entre {} et {}", "C'est entre {} et {}."),
    ("de {} à {}", "De {} à {}."),
    ("la salle est prise de {} à {}", "La salle est prise de {} à {}."),
    ("on commence à {} et on finit à {}", "On commence à {} et on finit à {}."),
    ("le premier train est à {} et le second à {}", "Le premier train est à {} et le second à {}."),
    ("je peux à {} ou à {}", "Je peux à {} ou à {}."),
    ("{} et {}", "{} et {}."),
    ("l'appel est à {} pas à {}", "L'appel est à {}, pas à {}."),
]


def gen_deux(rng):
    """Deux heures, de formes differentes, dans la meme phrase : le cas r7.
    Au moins une des deux est une forme « moins » ou « midi »."""
    p1, e1 = heure_relative(rng)
    p2, e2 = heure_relative(rng, formes=("moins", "moins", "midi"))
    if rng.random() < 0.5:
        p1, e1, p2, e2 = p2, e2, p1, e1
    sale, propre = rng.choice(DEUX)
    propre = propre.format(e1, e2)
    return sale.format(p1, p2), propre[0].upper() + propre[1:]


# Fragments combinables (meme lecon que gen_itn.gen_sans_nombre) : douze
# phrases figees tomberaient a quelques dizaines apres deduplication.
CONTRE_DEBUT = ["Il m'a fallu {} pour", "J'ai attendu {} pour", "Compte {} pour",
                "On a perdu {} pour", "Il faut {} pour", "Prévois {} pour"]
CONTRE_DUREE = ["un quart d'heure", "trois quarts d'heure", "une demi-heure",
                "au moins un quart d'heure", "au moins une demi-heure"]
CONTRE_FIN = ["trouver une place", "tout relire", "finir le dossier", "joindre le client",
              "passer la sécurité", "rentrer du bureau"]
CONTRE_QUAND = ["Je passe demain", "On signe jeudi", "Je t'appelle ce soir",
                "On livre en fin de semaine"]
CONTRE_SAUF = ["tu préfères lundi", "la réunion déborde", "le train soit annulé",
               "tu aies un empêchement"]


def gen_contre(rng):
    if rng.random() < 0.75:
        s = "%s %s." % (rng.choice(CONTRE_DEBUT).format(rng.choice(CONTRE_DUREE)),
                        rng.choice(CONTRE_FIN))
    else:
        s = "%s, à moins que %s." % (rng.choice(CONTRE_QUAND), rng.choice(CONTRE_SAUF))
    return s, s


FAMILLES = [
    ("moins", gen_moins, 35),
    ("midi", gen_midi, 15),
    ("deux", gen_deux, 30),
    ("contre", gen_contre, 20),     # contre-exemple
]


def main():
    n_total = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(SP, "pairs_heures.jsonl")
    rng = random.Random(SEED)
    noms, poids = [f[0] for f in FAMILLES], [f[2] for f in FAMILLES]
    fns = {f[0]: f[1] for f in FAMILLES}
    seen, rows, stats, tries = set(), [], collections.Counter(), 0
    # Les contre-exemples sont des phrases figees : sans plafond, la
    # deduplication les ferait tomber a quelques dizaines et la boucle tirerait
    # a vide. On les laisse se repeter AVEC des hesitations differentes.
    while len(rows) < n_total and tries < n_total * 40:
        tries += 1
        fam = rng.choices(noms, weights=poids)[0]
        dirty, clean = fns[fam](rng)
        if rng.random() < (0.5 if fam == "contre" else 0.18):
            h = rng.choice(HESITATIONS)
            if h:
                dirty = h + dirty[0].lower() + dirty[1:]
        if dirty in seen:
            continue
        seen.add(dirty)
        stats[fam] += 1
        rows.append({"id": "hrs-%05d" % len(rows), "file": "hrs-%s" % fam,
                     "source": "heures", "lang": "fr", "held_out": False,
                     "styling": "semi-formal", "structure": "prose", "context": "general",
                     "control": CONTROL, "dirty": dirty, "clean": clean})
    par_fam = collections.defaultdict(list)
    for r in rows:
        par_fam[r["file"]].append(r)
    for fam, group in par_fam.items():
        for r in rng.sample(group, max(1, int(len(group) * 0.08))):
            r["held_out"] = True
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("paires heures : %d  (%d tentatives)" % (len(rows), tries))
    for fam, _, _ in FAMILLES:
        print("%-10s %6d %5.1f%%" % (fam, stats[fam], 100.0 * stats[fam] / max(1, len(rows))))
    print("tenues a l'ecart : %d" % sum(1 for r in rows if r["held_out"]))
    print("-> %s" % out)


if __name__ == "__main__":
    main()
