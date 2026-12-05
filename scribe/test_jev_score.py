# -*- coding: utf-8 -*-
"""Tests du score composite et des portes — logique pure, sans Jev."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chemins                       # ajoute bancs/ a sys.path
import jev_score


def rep(**kw):
    """Une reponse Jev synthetique : noul=valeur, score=valeur, choice=distribution."""
    answers = {}
    for k, v in kw.items():
        if isinstance(v, dict):
            answers[k] = {"type": "choice", "choice": max(v, key=v.get),
                          "probabilities": v, "confidence": 0.9}
        elif isinstance(v, (int, float)):
            if k in ("readability", "structure", "disfluency_removal", "concision"):
                answers[k] = {"type": "score", "score": float(v),
                              "legend": {str(i): "n%d" % i for i in range(5)},
                              "probabilities": {}, "confidence": 0.9}
            else:
                answers[k] = {"type": "noul", "noul": float(v)}
    return {"model": "typesafe/jev-1.13.0", "answers": answers,
            "usage": {"input_tokens": 1, "output_tokens": 1, "cost": 0.0}}


PERFECT = dict(meaning_relation={"intact": 1.0, "equivalent": 0.0,
                                "degrade": 0.0, "inverse": 0.0,
                                "sans_rapport": 0.0},
               style_preserved=1.0, over_edited=0.0,
               negation_inverted=0.0, fact_changed=0.0, invented_content=0.0,
               information_lost=0.0, readability=4.0, structure=4.0,
               disfluency_removal=4.0, concision=4.0)


class TestValeurs(unittest.TestCase):
    def test_score_normalise(self):
        self.assertAlmostEqual(jev_score.score_normalise(rep(readability=2.0), "readability"), 0.5)

    def test_p_choix(self):
        r = rep(overall={"A": 0.7, "B": 0.2, "tie": 0.1})
        self.assertAlmostEqual(jev_score.p_choix(r, "overall", "A"), 0.7)

    def test_reponse_absente_leve(self):
        with self.assertRaises(KeyError):
            jev_score.p_noul(rep(meaning_preserved=1.0), "invented_content")

    def test_mauvais_type_leve(self):
        with self.assertRaises(ValueError):
            jev_score.p_noul(rep(readability=3.0), "readability")


class TestComposite(unittest.TestCase):
    def test_parfait(self):
        c = jev_score.composite(rep(**PERFECT))
        self.assertAlmostEqual(c["qualite"], 1.0)
        self.assertAlmostEqual(c["penalite"], 0.0)
        self.assertAlmostEqual(c["score"], 1.0)

    def test_penalite_hallucination(self):
        c = jev_score.composite(rep(**dict(PERFECT, invented_content=0.9)))
        self.assertAlmostEqual(c["penalite"], 0.45)
        self.assertLess(c["score"], 0.6)


class TestPortes(unittest.TestCase):
    def test_sortie_saine_acceptee(self):
        p = jev_score.portes(rep(**PERFECT))
        self.assertEqual(p["rejets"], [])
        self.assertEqual(p["revue"], [])
        self.assertTrue(jev_score.resume(rep(**PERFECT))["accepte_auto"])

    def test_hallucination_rejette_seule(self):
        p = jev_score.portes(rep(**dict(PERFECT, invented_content=0.5)))
        self.assertEqual([r["question"] for r in p["rejets"]], ["invented_content"])

    def test_sens_abaisse_rejette(self):
        r = rep(**dict(PERFECT, meaning_relation={
            "intact": 0.3, "equivalent": 0.2, "degrade": 0.5,
            "inverse": 0.0, "sans_rapport": 0.0}))
        p = jev_score.portes(r)
        self.assertIn("sens", [x["question"] for x in p["rejets"]])

    def test_relation_inverse_rejette(self):
        r = rep(**dict(PERFECT, meaning_relation={
            "intact": 0.2, "equivalent": 0.3, "degrade": 0.1,
            "inverse": 0.4, "sans_rapport": 0.0}))
        p = jev_score.portes(r)
        self.assertIn("meaning_relation:inverse",
                      [x["question"] for x in p["rejets"]])

    def test_faible_confiance_part_en_revue(self):
        r = rep(**PERFECT)
        r["answers"]["overall"] = {"type": "choice", "choice": "A",
                                   "probabilities": {"A": 0.4, "B": 0.3, "tie": 0.3},
                                   "confidence": 0.2}
        res = jev_score.resume(r)
        self.assertIn("overall", res["revue"])
        self.assertFalse(res["accepte_auto"])

    def test_portes_seuils_personnalises(self):
        r = rep(**dict(PERFECT, invented_content=0.15))
        self.assertEqual(jev_score.portes(r)["rejets"], [])
        self.assertTrue(jev_score.portes(
            r, seuils=[("invented_content", ">", 0.10)])["rejets"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
