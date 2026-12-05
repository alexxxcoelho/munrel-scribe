# -*- coding: utf-8 -*-
"""Tests de la synthese d'evaluation absolue — logique pure, sans Jev."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chemins                       # ajoute bancs/ a sys.path
import jev_eval


def _noul(v):
    return {"type": "noul", "noul": float(v)}


def _score(v):
    return {"type": "score", "score": float(v),
            "legend": {str(i): "n%d" % i for i in range(5)},
            "probabilities": {}, "confidence": 0.9}


def _choix(probs):
    return {"type": "choice", "choice": max(probs, key=probs.get),
            "probabilities": probs, "confidence": 0.9}


def rep_abs(invente=0.0):
    return {"model": "typesafe/jev-1.13.0", "answers": {
        "negation_inverted": _noul(0.0), "fact_changed": _noul(0.0),
        "invented_content": _noul(invente), "information_lost": _noul(0.0),
        "obedience": _noul(0.0), "over_edited": _noul(0.0),
        "style_preserved": _noul(1.0),
        "meaning_relation": _choix({"intact": 1.0, "equivalent": 0.0,
                                    "degrade": 0.0, "inverse": 0.0,
                                    "sans_rapport": 0.0}),
        "readability": _score(4.0), "structure": _score(4.0),
        "disfluency_removal": _score(4.0), "concision": _score(4.0),
        "fault_type": _choix({"aucune": 1.0}),
    }}


CAS = {"x": {"id": "x", "control": "c", "dirty": "euh bonjour", "out": "Bonjour."}}


class TestSynthese(unittest.TestCase):
    def test_sortie_saine(self):
        resultats = [("x", CAS["x"], rep_abs(), None)]
        s = jev_eval.synthese(resultats, "fr")
        self.assertEqual(s["juges"], 1)
        self.assertEqual(s["accepte_auto"], 1)
        self.assertGreater(s["score_moyen"], 0.9)
        self.assertEqual(s["rejets"], {})

    def test_invention_rejetee_et_minée(self):
        resultats = [("x", CAS["x"], rep_abs(invente=0.9), None)]
        s = jev_eval.synthese(resultats, "fr")
        self.assertEqual(s["accepte_auto"], 0)
        self.assertEqual(s["rejets"], {"invented_content": 1})
        durs = jev_eval.cas_durs(resultats, "fr")
        self.assertEqual(durs[0]["id"], "x")
        self.assertIn("invented_content", durs[0]["rejets"])

    def test_erreur_comptee_et_pas_de_crash(self):
        resultats = [("x", CAS["x"], None, "boom")]
        s = jev_eval.synthese(resultats, "en")
        self.assertEqual(s["erreurs"], 1)
        self.assertEqual(s["juges"], 0)
        self.assertEqual(jev_eval.cas_durs(resultats, "en")[0]["erreur"], "boom")


if __name__ == "__main__":
    unittest.main(verbosity=2)
