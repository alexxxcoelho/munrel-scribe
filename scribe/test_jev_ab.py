# -*- coding: utf-8 -*-
"""Tests de l'agregation A/B Jev — logique pure, sans reseau.

On ne teste pas le jugement de Jev (c'est la calibration), mais que la lecture
du verdict est juste : mapping A/B -> tuned/base, miroir, egalite forcee,
test de signe.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chemins                       # ajoute bancs/ a sys.path
import jev_ab


def choix(probs):
    return {"type": "choice", "choice": max(probs, key=probs.get),
            "probabilities": probs, "confidence": 0.9}


def rep(overall, autre=None):
    autre = autre or {"A": 0.34, "B": 0.33, "tie": 0.33}
    return {"model": "typesafe/jev-1.13.0",
            "answers": {q: choix(overall if q == "overall" else autre)
                        for q in jev_ab.QUESTIONS}}


def passe(cid, genre, key, overall, erreur=None):
    c = {"id": cid, "genre": genre, "key": key}
    if erreur:
        c["erreur"] = erreur
    else:
        c["rep"] = rep(overall)
    return c


TUNED = {"A": 0.85, "B": 0.10, "tie": 0.05}
BASE = {"A": 0.10, "B": 0.85, "tie": 0.05}
TIE = {"A": 0.10, "B": 0.10, "tie": 0.80}
KEY = {"A": "tuned", "B": "base"}


class TestSynthese(unittest.TestCase):
    def test_candidat_gagne_et_miroir_coherent(self):
        cas = [passe("c1", "principal", KEY, TUNED),
               passe("c1", "miroir", jev_ab.cle_miroir(KEY), BASE),  # B gagne = tuned
               passe("c1", "egalite", KEY, TIE)]
        s = jev_ab.synthese(cas)
        self.assertEqual((s["tuned"], s["base"], s["egalite"]), (1, 0, 0))
        self.assertEqual(s["miroir"], {"n": 1, "ok": 1})
        self.assertEqual(s["egalite_forcee"], {"n": 1, "ok": 1})
        self.assertGreater(s["z"], 0)

    def test_base_gagne(self):
        cas = [passe("c1", "principal", KEY, BASE)]
        s = jev_ab.synthese(cas)
        self.assertEqual((s["tuned"], s["base"]), (0, 1))
        self.assertLess(s["z"], 0)

    def test_miroir_incoherent_detecte(self):
        cas = [passe("c1", "principal", KEY, TUNED),
               passe("c1", "miroir", jev_ab.cle_miroir(KEY), TUNED)]  # suit le slot
        s = jev_ab.synthese(cas)
        self.assertEqual(s["miroir"], {"n": 1, "ok": 0})

    def test_egalite_forcee_non_tie_compte_faux(self):
        cas = [passe("c1", "principal", KEY, TUNED),
               passe("c1", "egalite", KEY, TUNED)]  # A=B mais Jev ne dit pas tie
        s = jev_ab.synthese(cas)
        self.assertEqual(s["egalite_forcee"], {"n": 1, "ok": 0})

    def test_masse_moyenne_et_erreurs(self):
        cas = [passe("c1", "principal", KEY, {"A": 0.6, "B": 0.3, "tie": 0.1}),
               passe("c2", "principal", KEY, None, erreur="boom")]
        s = jev_ab.synthese(cas)
        self.assertAlmostEqual(s["p_tuned_moyen"], 0.6)
        self.assertEqual(s["erreurs"], 1)

    def test_cle_inversee_en_principe(self):
        inv = {"A": "base", "B": "tuned"}
        s = jev_ab.synthese([passe("c1", "principal", inv, TUNED)])
        self.assertEqual(s["base"], 1)          # A gagne, mais A = base


if __name__ == "__main__":
    unittest.main(verbosity=2)
