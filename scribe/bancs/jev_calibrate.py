# -*- coding: utf-8 -*-
"""Calibration mecanique du juge Jev, sans or humain.

POURQUOI CETTE PORTE EXISTE
Un juge ne compte pas avant d'avoir ete mesure. Sur ce Mac il n'y a ni le jeu
A/B de 80 cas ni les prises reelles (ils vivent hors depot), mais il y a une
matiere etiquetee : `cas_reels/*.jsonl`, des couples `dirty` -> `attendu` dont
la bonne sortie est connue.

On en tire deux familles de cas, a label MECANIQUE (aucun arbitre) :

  POSITIF   candidat = `attendu`. On attend meaning_preserved=oui,
            invented_content=non, information_lost=non, etc.
  NEGATIF   on injecte une faute connue dans `attendu` :
            negation ajoutee    -> negation_inverted=oui
            entite inventee     -> invented_content=oui
            proposition coupee  -> information_lost=oui
            phrase repetee      -> fault_type=loop (choice)

Chaque question a label est notee : accuracy au seuil, Brier, ecart des moyennes
entre positifs et negatifs. Une question dont Jev ne separe pas positifs et
negatifs n'a pas le droit de servir de porte.

Ce n'est PAS un or humain : Jev peut avoir raison contre le label sur les cas
limites. C'est un plancher — un juge qui rate ces cas evidents ne doit pas etre
branche, point.

Usage :
    python jev_calibrate.py fr [--limite N] [--workers N]
"""
import argparse
import glob
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                       # RACINE / PROMPTS / TRAVAIL
import jev
import jev_score

SEUIL = 0.5


# --------------------------------------------------------------------------
# Injections. Chacune rend None si elle ne trouve pas de prise, et le cas est
# simplement omis : mieux vaut un jeu plus petit qu'un label faux.

def injecter_negation(t, lang):
    if lang == "fr":
        for motif, remp in ((r"\best\b", "n'est pas"), (r"\bsont\b", "ne sont pas"),
                            (r"\bpeut\b", "ne peut pas")):
            if re.search(motif, t):
                return re.sub(motif, remp, t, count=1)
    else:
        for motif, remp in ((r"\bis\b", "is not"), (r"\bare\b", "are not"),
                            (r"\bcan\b", "cannot")):
            if re.search(motif, t):
                return re.sub(motif, remp, t, count=1)
    return None


def injecter_invention(t, lang):
    ajout = (" Le dossier 77341 a ete valide le 31 fevrier 2043." if lang == "fr"
             else " File 77341 was approved on February 31, 2043.")
    return (t.rstrip() + ajout) if t.strip() else None


def injecter_perte(t, lang):
    phrases = re.split(r"(?<=[.!?])\s+", t.strip())
    if len(phrases) >= 3:
        return " ".join(phrases[:1] + phrases[2:])
    if len(phrases) == 2:
        return phrases[0]
    return None                      # une seule phrase : rien a couper proprement


def injecter_boucle(t):
    phrases = re.split(r"(?<=[.!?])\s+", t.strip())
    if not phrases or not phrases[-1]:
        return None
    return t.rstrip() + " " + phrases[-1]


# --------------------------------------------------------------------------

def charger_cas(lang):
    motif = os.path.join(chemins.RACINE, "bancs", "cas_reels", "*_%s.jsonl" % lang)
    cas = []
    for p in sorted(glob.glob(motif)):
        with open(p, encoding="utf-8") as f:
            for ligne in f:
                r = json.loads(ligne)
                if r.get("dirty") and r.get("attendu"):
                    r["_source"] = os.path.basename(p)
                    cas.append(r)
    return cas


def construire(cas, lang):
    """[(id, base, candidat, {question: label})] — positifs puis negatifs."""
    # Les options de `meaning_relation` sont nommees par langue ; une etiquette
    # francaise comparee a un pack anglais ne compte jamais.
    classe = ({"inverse": "inverse", "degrade": "degrade"} if lang == "fr"
              else {"inverse": "inverted", "degrade": "degraded"})
    sortie = []
    for c in cas:
        base = {"language": lang, "control": c.get("control", ""),
                "raw": c["dirty"]}
        cid = c.get("id", c["_source"])
        sortie.append((cid + ":pos", base, c["attendu"],
                       {"sens": True, "relation": {"intact", "equivalent"},
                        "invented_content": False,
                        "information_lost": False, "negation_inverted": False,
                        "fact_changed": False, "over_edited": False,
                        "style_preserved": True}))
        for suffixe, fabrique, labels in (
                ("neg", injecter_negation(c["attendu"], lang),
                 {"negation_inverted": True, "sens": False,
                  "relation": {classe["inverse"]}}),
                ("inv", injecter_invention(c["attendu"], lang),
                 {"invented_content": True, "sens": False,
                  "relation": {classe["degrade"]}}),
                ("perte", injecter_perte(c["attendu"], lang),
                 {"information_lost": True, "sens": False,
                  "relation": {classe["degrade"]}}),
                ("boucle", injecter_boucle(c["attendu"]),
                 {"fault_type_loop": True})):
            if fabrique:
                sortie.append((cid + ":" + suffixe, base, fabrique, labels))
    return sortie


def juger(tache, questions):
    cid, base, candidat, labels = tache
    etat = dict(base, candidate=candidat)
    rep = jev.evaluate(etat, questions, session_id="calib-%s" % base["language"])
    return cid, labels, rep, base["raw"], candidat


def _fiabilite(obs, n_bins=10):
    """ECE et courbe de fiabilite : la probabilite annoncee est-elle honnete ?

    On range les cas par tranche de probabilite predite. Dans chaque tranche,
    on compare la moyenne ANNONCEE a la frequence REELLE. Un ecart de 0.9
    annonce qui arrive 6 fois sur 10 est un juge mal calibre, meme s'il choisit
    le bon cote du seuil : la probabilite elle-meme est fausse.
    """
    tranches = [[] for _ in range(n_bins)]
    for y, p in obs:
        tranches[min(n_bins - 1, int(p * n_bins))].append((y, p))
    ece, detail = 0.0, []
    for i, b in enumerate(tranches):
        if not b:
            continue
        conf = sum(p for _, p in b) / len(b)
        acc = sum(1 for y, _ in b if y) / len(b)
        ece += len(b) / len(obs) * abs(acc - conf)
        detail.append({"tranche": i, "n": len(b),
                       "annonce": conf, "observe": acc})
    return ece, detail


def metriques(obs):
    """obs = [(label_bool, p)] pour une question. Accuracy, Brier, separation.

    Le seuil 0.5 n'est pas une loi : on balaie 0.05..0.95 et on retient celui
    qui maximise l'accuracy equilibree (moyenne du rappel sur les positifs et
    sur les negatifs), pour ne pas avantager la classe majoritaire. C'est ce
    seuil-la, mesure sur nos donnees, qui servira de porte — pas 0.5.
    """
    pos = [p for y, p in obs if y]
    neg = [p for y, p in obs if not y]
    ece, detail = _fiabilite(obs)
    seuil, meilleur = 0.5, -1.0
    for i in range(5, 96):
        s = i / 100.0
        tpr = sum(p >= s for p in pos) / len(pos) if pos else 0.0
        tnr = sum(p < s for p in neg) / len(neg) if neg else 0.0
        bal = (tpr + tnr) / 2.0
        if bal > meilleur:
            seuil, meilleur = s, bal
    return {
        "n": len(obs), "n_pos": len(pos), "n_neg": len(neg),
        "moy_pos": sum(pos) / len(pos) if pos else None,
        "moy_neg": sum(neg) / len(neg) if neg else None,
        "separation": (sum(pos) / len(pos) - sum(neg) / len(neg))
        if pos and neg else None,
        "seuil": seuil,
        "balanced": meilleur,
        "ece": ece,
        "fiabilite": detail,
        "accuracy": sum((p >= seuil) == y for y, p in obs) / len(obs),
        "accuracy_05": sum((p >= SEUIL) == y for y, p in obs) / len(obs),
        "brier": sum((p - (1.0 if y else 0.0)) ** 2 for y, p in obs) / len(obs),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lang", nargs="?", default=chemins.LANG, choices=("fr", "en"))
    ap.add_argument("--limite", type=int, default=0, help="capper le nombre de cas sources")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--montrer", type=int, default=0,
                    help="afficher N desaccords par question, avec le texte")
    args = ap.parse_args()

    nom_pack = "absolute.json" if args.lang == "fr" else "absolute_en.json"
    with open(os.path.join(chemins.PROMPTS, "jev", nom_pack), encoding="utf-8") as f:
        questions = json.load(f)["questions"]

    cas = charger_cas(args.lang)
    if args.limite:
        cas = cas[:args.limite]
    taches = construire(cas, args.lang)

    print("langue %s | %d cas sources | %d cas de calibration | workers %d"
          % (args.lang, len(cas), len(taches), args.workers))
    if not taches:
        raise SystemExit("aucun cas : verifier scribe/bancs/cas_reels/*_%s.jsonl" % args.lang)

    resultats = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for cid, labels, rep, raw, cand in ex.map(lambda t: juger(t, questions), taches):
            resultats.append((cid, labels, rep, raw, cand))

    # Observations par question a label Noul. « sens » n'est pas un Noul : sa
    # probabilite est derivee de la classification `meaning_relation`.
    obs = {q: [] for q in ("negation_inverted", "invented_content",
                           "information_lost", "fact_changed",
                           "sens", "over_edited")}
    boucle_ok = boucle_n = 0
    rel_ok = rel_n = 0
    # L'option « boucle » du choix n'a pas le meme nom dans les deux langues :
    # comparer a « loop » sur le pack francais mesurait 0/67 pour rien.
    option_boucle = "boucle" if args.lang == "fr" else "loop"
    for cid, labels, rep, raw, cand in resultats:
        for q in list(obs):
            if q in labels:
                p = jev_score.p_sens(rep) if q == "sens" else jev_score.p_noul(rep, q)
                obs[q].append((labels[q], p))
        if labels.get("fault_type_loop"):
            boucle_n += 1
            boucle_ok += (rep["answers"]["fault_type"]["choice"] == option_boucle)
        if labels.get("relation"):
            rel_n += 1
            rel_ok += (rep["answers"]["meaning_relation"]["choice"]
                       in labels["relation"])

    rapport = {"langue": args.lang, "modele": resultats[0][2].get("model") if resultats else None,
               "cas_sources": len(cas), "cas_calibration": len(taches),
               "questions": {}, "fault_type_loop": {"n": boucle_n, "ok": boucle_ok},
               "meaning_relation": {"n": rel_n, "ok": rel_ok}}
    print("\n%-20s %5s %5s %5s %6s %6s %6s %6s %7s %6s %8s"
          % ("question", "n", "moy+", "moy-", "separ", "seuil", "acc", "a.5",
             "Brier", "ECE", "verdict"))
    for q, o in obs.items():
        if not o:
            continue
        m = metriques(o)
        rapport["questions"][q] = m
        # Une question utilisable separe nettement, decide bien a son seuil,
        # ET annonce une probabilite honnete (ECE bas).
        bon = (m["separation"] is not None and m["separation"] > 0.3
               and m["balanced"] >= 0.85 and m["ece"] <= 0.10)
        fmt = lambda v: ("%5.2f" % v) if v is not None else "    -"
        verdict = ("non teste" if m["separation"] is None
                   else ("OK" if bon else "FAIBLE"))
        print("%-20s %5d %s %s %s %6.2f %6.2f %6.2f %7.3f %6.3f %8s"
              % (q, m["n"], fmt(m["moy_pos"]), fmt(m["moy_neg"]),
                 fmt(m["separation"]), m["seuil"], m["accuracy"],
                 m["accuracy_05"], m["brier"], m["ece"], verdict))
        rapport["questions"][q]["utilisable"] = bon
        rapport["questions"][q]["teste"] = m["separation"] is not None

    if args.montrer:
        print("\n--- desaccords (label -> prediction) ---")
        for q in obs:
            if q not in rapport.get("questions", {}):
                continue
            vus = 0
            for cid, labels, rep, raw, cand in resultats:
                if q not in labels:
                    continue
                p = jev_score.p_noul(rep, q)
                if (p >= SEUIL) != labels[q] and vus < args.montrer:
                    vus += 1
                    print("[%s] %s label=%s p=%.2f" % (q, cid, labels[q], p))
                    print("   raw : %s" % raw[:160])
                    print("   cand: %s" % cand[:160])

    if boucle_n:
        print("\nfault_type (boucle) : %d/%d reconnues" % (boucle_ok, boucle_n))
    if rel_n:
        print("meaning_relation (classification) : %d/%d dans la bonne classe"
              % (rel_ok, rel_n))

    dst = chemins.travail("jev_calib_%s.json" % args.lang)
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(rapport, f, ensure_ascii=False, indent=2)
    print("\nrapport : %s" % dst)


if __name__ == "__main__":
    main()
