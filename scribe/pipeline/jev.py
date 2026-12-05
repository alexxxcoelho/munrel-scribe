# -*- coding: utf-8 -*-
"""Jev (TypeSafe System One) comme juge : etat + questions typees -> reponses proba.

Jev ne redige pas. On lui donne un ETAT (le texte a juger) et des QUESTIONS
typees (`noul` = probabilite oui/non, `choice` = une option parmi N avec sa
distribution, `score` = une position sur une echelle), et il rend une reponse
par question. C'est un juge, jamais un professeur : il ne produit aucun texte.

POURQUOI OPENROUTER
Le transport passe par la route alpha « Decisions » d'OpenRouter, qui expose
exactement le schema TypeSafe (`state` + `questions`) sans attendre la liste
d'acces de TypeSafe :

    POST https://openrouter.ai/api/alpha/decisions
    {"model": "typesafe/jev-1.13", "state": ..., "questions": {...}}

(Le chemin reel n'est PAS sous `/api/v1` : la doc OpenAPI annonce
`servers: /api/v1` + path `/api/alpha/decisions`, mais le `404` mesure dit que
la route vit a la racine, `/api/alpha/decisions`. Les quatre variantes ont ete
testees ; seule celle-ci repond.)

La reponse porte le modele REEL derriere l'alias (`typesafe/jev-1.13`), ce qui
permet de detecter une derive de version, et un `usage.cost` en dollars, ce qui
permet de tenir un registre de depense comme `budget.py`.

Aucune dependance : urllib, comme `llm.py`. Le SDK `openrouter` existe mais
n'apporte rien ici et ajouterait une bibliotheque au pipeline.

MODE FIXTURES
Les tests ne touchent pas le reseau. `JEV_FIXTURES=<dossier>` fait lire une
reponse deja enregistree (indexee par l'empreinte de la requete) ; si elle
manque, l'appel part une fois sur le reseau et la reponse est enregistree. La
suite de tests tourne donc hors ligne, et la phase de calibration rejoue les
memes entrees sans rappeler l'API.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

ENDPOINT = os.environ.get(
    "JEV_ENDPOINT", "https://openrouter.ai/api/alpha/decisions")
MODELE = os.environ.get("JEV_MODEL", "typesafe/jev-1.13")
KEYS_PATH = os.path.expanduser("~/.budgie/custom_api_keys.json")
FIXTURES = os.environ.get("JEV_FIXTURES")

# Bornes du modele, verifiees cote client pour echouer en clair plutot qu'en 422.
CHOIX_MAX = 255
SCORE_MIN_NIVEAUX, SCORE_MAX_NIVEAUX = 2, 10
TYPES = ("noul", "choice", "score")
CODES_A_REESSAYER = (429, 500, 502, 503, 504, 524, 529)


def _cle():
    """La cle OpenRouter : variable d'environnement d'abord, fichier ensuite.

    Le fichier est le meme que celui de `llm.py` (`~/.budgie/custom_api_keys.json`),
    ou la cle s'appelle `openrouter`. Une cle absente leve tout de suite : un
    juge muet qui rendrait un verdict vide serait pire que l'arret.
    """
    k = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("JEV_API_KEY")
    if k:
        return k
    try:
        with open(KEYS_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    k = d.get("openrouter")
    if not k:
        raise RuntimeError(
            "aucune cle OpenRouter (OPENROUTER_API_KEY, ou "
            "~/.budgie/custom_api_keys.json:openrouter)")
    return k


def valider(questions):
    """Verifie les questions contre les bornes du modele, avant l'appel.

    Un `choice` sans options, un `score` a un seul niveau ou a onze, un type
    inconnu : autant de 422 qui coutent un aller-retour et ne disent pas quel
    fichier de pack est fautif. On echoue ici, en nommant la question.
    """
    if not isinstance(questions, dict) or not questions:
        raise ValueError("questions doit etre un objet non vide")
    for qid, q in questions.items():
        if not isinstance(q, dict):
            raise ValueError("%s : une question doit etre un objet" % qid)
        t = q.get("type")
        if t not in TYPES:
            raise ValueError("%s : type inconnu %r (attendu %s)"
                             % (qid, t, ", ".join(TYPES)))
        if not isinstance(q.get("instructions"), (str, dict, list)):
            raise ValueError("%s : instructions manquantes" % qid)
        crit = q.get("criteria")
        if t == "choice":
            if not isinstance(crit, dict) or not crit:
                raise ValueError("%s : choice exige des criteria non vides" % qid)
            if len(crit) > CHOIX_MAX:
                raise ValueError("%s : choice limite a %d options, %d fournies"
                                 % (qid, CHOIX_MAX, len(crit)))
        elif t == "score":
            if not isinstance(crit, list) or not (SCORE_MIN_NIVEAUX
                                                  <= len(crit) <= SCORE_MAX_NIVEAUX):
                n = len(crit) if isinstance(crit, list) else "aucun"
                raise ValueError("%s : score exige %d a %d niveaux, %s fournis"
                                 % (qid, SCORE_MIN_NIVEAUX, SCORE_MAX_NIVEAUX, n))
        elif crit is not None and not isinstance(crit, dict):
            raise ValueError("%s : criteria de noul doit etre un objet" % qid)
    return questions


def empreinte(corps):
    """L'identite stable d'une requete : modele + etat + questions, tries.

    Sert d'index de fixture et de cle de cache. Le tri des cles rend deux
    requetes identiques a l'ordre pres ; `ensure_ascii=False` evite que deux
    graphies d'accents donnent deux empreintes.
    """
    canonique = json.dumps(
        {"model": corps.get("model"), "state": corps.get("state"),
         "questions": corps.get("questions")},
        sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonique.encode("utf-8")).hexdigest()[:16]


def _chemin_fixture(emp):
    return os.path.join(FIXTURES, emp + ".json") if FIXTURES else None


def _envoyer(corps, timeout):
    """Un seul aller-retour HTTP. La boucle de reprise est dans `evaluate`."""
    data = json.dumps(corps, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT, data=data,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + _cle()})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def evaluate(state, questions, session_id=None, retries=4, timeout=120):
    """Juge un etat, rend la reponse brute de Jev (`answers`, `model`, `usage`).

    `session_id` regroupe des appels d'un meme run pour l'observabilite ; Jev
    ne le voit jamais. La reponse porte `model`, la version REELLE derriere
    l'alias, et `usage.cost` : les deux sont a consigner avec le resultat.
    """
    valider(questions)
    corps = {"model": MODELE, "state": state, "questions": questions}
    if session_id:
        corps["session_id"] = session_id

    emp = empreinte(corps)
    chemin = _chemin_fixture(emp)
    if chemin and os.path.exists(chemin):
        with open(chemin, encoding="utf-8") as f:
            rep = json.load(f)
        rep["fixture"] = True
        return rep

    derniere = None
    for essai in range(retries):
        try:
            rep = _envoyer(corps, timeout)
        except urllib.error.HTTPError as e:
            if e.code not in CODES_A_REESSAYER:
                raise
            derniere = e
            time.sleep(2 ** essai)
            continue
        except Exception as e:                 # reseau coupe, DNS, timeout
            derniere = e
            time.sleep(2 ** essai)
            continue
        if chemin:
            with open(chemin, "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
        return rep
    raise RuntimeError("Jev : echec apres %d tentatives : %s" % (retries, derniere))


def cout(rep):
    """Le cout en dollars rapporte par la reponse, 0.0 s'il est absent."""
    try:
        return float((rep.get("usage") or {}).get("cost") or 0.0)
    except (TypeError, ValueError):
        return 0.0


if __name__ == "__main__":
    # Essai manuel de la route. Enregistre la reponse si JEV_FIXTURES est pose.
    etat = {"language": "fr", "control": "[Styling: neutral] [Lang: fr]",
            "raw": "alors euh moi je voulais dire que le rendez-vous est a 15h",
            "candidate": "Le rendez-vous est à 15 h."}
    questions = {
        "meaning_preserved": {
            "type": "noul",
            "instructions": "`candidate` préserve-t-il le sens et l'intention de `raw` ?",
        },
    }
    rep = evaluate(etat, questions, session_id="jev-essai")
    print(json.dumps({"model": rep.get("model"), "answers": rep.get("answers"),
                      "cost": cout(rep), "fixture": rep.get("fixture", False)},
                     ensure_ascii=False, indent=2))
