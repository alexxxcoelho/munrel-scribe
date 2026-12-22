# -*- coding: utf-8 -*-
"""Lecture des fichiers Transcriber (`.trs`) : CFPP2000, ESLO, ESLO-MD, TCOF.

Les quatre corpus d'entretiens du round « donnees reelles » partagent ce
format. On n'en garde que ce dont `unites.couper` a besoin : des segments
(debut, fin, texte) d'UN SEUL locuteur.

  - un tour a plusieurs locuteurs (`speaker="spk1 spk2"`, chevauchement) est
    ecarte en entier : l'audio y melange deux voix, et l'unite doit n'en
    contenir qu'une ;
  - un tour est decoupe a chacun de ses `<Sync time=...>` : c'est le seul
    horodatage interne que le format porte ;
  - le texte garde les mots prononces, sans `<Event>` ni `<Comment>`. Il ne
    sert qu'au controle qualite (`ref_text`), jamais de cible.

Les tours sont rendus par locuteur, dans l'ordre : un silence de plus de 3 s
ou la parole d'un autre locuteur coupe l'unite (`unites.couper` voit l'ecart
de temps), ce qui suffit pour qu'une unite reste dans un seul tour de parole.
"""
import collections, re
import xml.etree.ElementTree as ET

_ESPACES = re.compile(r"\s+")


def _texte_propre(t):
    # Conventions de transcription courantes : (xxx) inaudible, ### incomprehensible,
    # crochets d'annotation. On les retire ; les troncatures « vou- » restent.
    t = re.sub(r"\[[^\]]*\]|\(\(?[^)]*\)?\)|#+|\*+|<[^>]*>", " ", t)
    return _ESPACES.sub(" ", t).strip()


def lire(chemin):
    """-> {locuteur: [(debut, fin, texte), ...]}, noms de locuteurs, stats."""
    racine = ET.parse(chemin).getroot()
    noms = {s.get("id"): s.get("name", "") for s in racine.iter("Speaker")}
    par_loc = collections.defaultdict(list)
    stats = collections.Counter()
    for turn in racine.iter("Turn"):
        spk = (turn.get("speaker") or "").strip()
        debut_tour, fin_tour = float(turn.get("startTime")), float(turn.get("endTime"))
        if not spk:
            continue
        if " " in spk:
            stats["tours a plusieurs voix"] += 1
            continue
        morceaux, t0, buf = [], debut_tour, [turn.text or ""]
        for el in turn:
            if el.tag == "Sync":
                morceaux.append((t0, float(el.get("time")), " ".join(buf)))
                t0, buf = float(el.get("time")), []
            buf.append(el.tail or "")
        morceaux.append((t0, fin_tour, " ".join(buf)))
        for a, b, t in morceaux:
            t = _texte_propre(t)
            if t and b > a:
                par_loc[spk].append((a, b, t))
                stats["segments"] += 1
                stats["secondes"] += b - a
                if b - a > 29.5:
                    stats["secondes dans des segments > 30 s"] += b - a
    for spk in par_loc:
        par_loc[spk].sort()
    return dict(par_loc), noms, stats
