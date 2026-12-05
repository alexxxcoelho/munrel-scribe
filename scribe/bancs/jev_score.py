# -*- coding: utf-8 -*-
"""Score composite et portes, calcules EN CODE a partir des reponses Jev.

Jev rend des primitives typees et des probabilites ; il ne rend pas de verdict
agrege. Ce module fait la seule partie qui doit rester chez nous : ponderer les
dimensions, soustraire les penalites, et decider si une sortie passe les portes.

POURQUOI PAS UN SEUL SCORE
Une negation inversee ou une proposition disparue ne se rattrape pas : elles
doivent pouvoir REJETER seules, quel que soit le reste du texte. D'ou des
portes eliminatoires separees du score. Le score ordonne ; les portes ecartent.

AVERTISSEMENT DE CALIBRATION
Les poids et les seuils ci-dessous sont des valeurs de depart, PAS des verites.
Tant que `jev_calibrate.py` ne les a pas mesures sur un or, ils ne doivent pas
decider d'un build. Voir les regles de lecture dans release/EVALUATION.md.
"""

# Valeurs de depart (calibration requise avant usage en decision).
# Le sens n'est pas un oui/non : c'est une CLASSIFICATION (`meaning_relation`),
# et la part de sens garde est P(intact) + P(equivalent).
POIDS = {
    "sens": 0.30,
    "readability": 0.20,
    "structure": 0.15,
    "disfluency_removal": 0.15,
    "style_preserved": 0.10,
    "concision": 0.10,
}
PENALITES = {
    "invented_content": 0.50,
    "information_lost": 0.40,
    "over_edited": 0.20,
}
CONFIANCE_REVUE = 0.50     # en dessous, une reponse Choice part en revue
SEUIL_INVERSE = 0.20       # P(inverse) au-dela : rejet
SEUIL_ETRANGER = 0.20      # P(sans_rapport) au-dela : rejet

# Seuils mesures par `jev_calibrate.py` (rapports jev_calib_{fr,en}.json,
# 2026-09-19), choisis pour maximiser l'accuracy equilibree quand l'ECE reste
# sous 0.11. `fact_changed` n'est PAS mesure (aucune faute injectee) : il garde
# le seuil a la main. `sens` est la part de sens garde (intact + equivalent).
SEUILS_MESURES = {
    "fr": {"negation_inverted": 0.15, "invented_content": 0.36,
           "information_lost": 0.14, "fact_changed": 0.20, "sens": 0.74},
    "en": {"negation_inverted": 0.13, "invented_content": 0.33,
           "information_lost": 0.25, "fact_changed": 0.20, "sens": 0.65},
}


def seuils(lang):
    """Les seuils de porte d'une langue, mesures quand on a pu l'etre."""
    return dict(SEUILS_MESURES.get(lang, SEUILS_MESURES["fr"]))


def _reponse(rep, qid):
    try:
        return rep["answers"][qid]
    except (KeyError, TypeError):
        raise KeyError("reponse Jev absente pour la question %r" % qid)


def p_noul(rep, qid):
    """La probabilite que la reponse a une question `noul` soit « oui »."""
    a = _reponse(rep, qid)
    if a.get("type") != "noul":
        raise ValueError("%s : type %r, pas noul" % (qid, a.get("type")))
    return float(a["noul"])


def p_choix(rep, qid, option):
    """La probabilite d'une option d'une question `choice`."""
    a = _reponse(rep, qid)
    if a.get("type") != "choice":
        raise ValueError("%s : type %r, pas choice" % (qid, a.get("type")))
    return float((a.get("probabilities") or {}).get(option, 0.0))


def score_normalise(rep, qid):
    """Un `score` ramene dans [0, 1] : position / (nombre de niveaux - 1)."""
    a = _reponse(rep, qid)
    if a.get("type") != "score":
        raise ValueError("%s : type %r, pas score" % (qid, a.get("type")))
    niveaux = len(a.get("legend") or {})
    if niveaux < 2:
        raise ValueError("%s : score sans echelle exploitable" % qid)
    return float(a["score"]) / (niveaux - 1)


def p_sens(rep):
    """La part de sens gardee : P(intact) + P(equivalent) de la classification."""
    return (p_choix(rep, "meaning_relation", "intact")
            + p_choix(rep, "meaning_relation", "equivalent"))


def valeur(rep, qid):
    """La valeur [0, 1] d'une dimension, quel que soit son type."""
    if qid == "sens":
        return p_sens(rep)
    t = _reponse(rep, qid).get("type")
    if t == "noul":
        return p_noul(rep, qid)
    if t == "score":
        return score_normalise(rep, qid)
    raise ValueError("%s : type %r non pondere" % (qid, t))


def composite(rep, poids=None, penalites=None):
    """Qualite, penalite, score final. Chaque terme est dans [0, 1]."""
    poids = poids or POIDS
    penalites = penalites or PENALITES
    qualite = sum(w * valeur(rep, q) for q, w in poids.items())
    penalite = sum(p * p_noul(rep, q) for q, p in penalites.items())
    return {"qualite": qualite, "penalite": penalite,
            "score": qualite - penalite}


def portes(rep, seuils=None, lang="fr"):
    """Les portes franchies et les questions a faible confiance.

    `rejets` non vide => la sortie ne peut pas etre acceptee automatiquement.
    `revue` non vide => une reponse etait trop peu sure pour compter seule.

    Sans `seuils` explicites, on prend ceux MESURES pour la langue. Un appelant
    qui passe une liste garde l'ancien comportement (utile en test).
    """
    if seuils is None:
        n = globals()["seuils"](lang)
        liste = [(q, ">", n[q]) for q in ("negation_inverted", "invented_content",
                                          "information_lost", "fact_changed")]
        seuil_sens = n["sens"]
    else:
        liste, seuil_sens = seuils, 0.90

    rejets = []
    for qid, sens, seuil in liste:
        v = p_noul(rep, qid)
        if (sens == ">" and v > seuil) or (sens == "<" and v < seuil):
            rejets.append({"question": qid, "valeur": v,
                           "seuil": seuil, "sens": sens})
    # Le sens est une classification, pas un oui/non : la porte porte sur la
    # masse restee bonne (intact + equivalent) et sur les classes qui, seules,
    # condamnent (inverse, sans_rapport).
    if "meaning_relation" in (rep.get("answers") or {}):
        v = p_sens(rep)
        if v < seuil_sens:
            rejets.append({"question": "sens", "valeur": v,
                           "seuil": seuil_sens, "sens": "<"})
        for classe, seuil in (("inverse", SEUIL_INVERSE),
                              ("sans_rapport", SEUIL_ETRANGER)):
            v = p_choix(rep, "meaning_relation", classe)
            if v > seuil:
                rejets.append({"question": "meaning_relation:" + classe,
                               "valeur": v, "seuil": seuil, "sens": ">"})
    revue = []
    for qid, a in (rep.get("answers") or {}).items():
        # La confiance d'un Score a 5 niveaux est structurellement basse (la
        # masse se repartit sur l'echelle) : l'exiger haute ferait passer
        # presque toute sortie en revue. La revue ne porte donc que sur les
        # questions de DECISION, ou la masse doit se concentrer.
        if a.get("type") == "choice":
            c = a.get("confidence")
            if c is not None and float(c) < CONFIANCE_REVUE:
                revue.append({"question": qid, "confiance": float(c)})
    return {"rejets": rejets, "revue": revue}


def resume(rep, poids=None, penalites=None, seuils=None, lang="fr"):
    """Le tout, pour un rapport : score, portes, et acceptation automatique."""
    c = composite(rep, poids, penalites)
    p = portes(rep, seuils, lang)
    # Une porte peut rejeter seule ; elle ne peut jamais accepter seule.
    c["rejets"] = [r["question"] for r in p["rejets"]]
    c["revue"] = [r["question"] for r in p["revue"]]
    c["accepte_auto"] = not p["rejets"] and not p["revue"]
    return c
