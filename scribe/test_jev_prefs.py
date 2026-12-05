# -*- coding: utf-8 -*-
"""Tests du choix chosen/rejected — logique pure, sans Jev."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chemins                       # ajoute bancs/ a sys.path
import jev_prefs


class TestChoisir(unittest.TestCase):
    def test_meilleur_score_gagne_parmi_ceux_qui_passent(self):
        choix = jev_prefs.choisir([("a", 0.8, True), ("b", 0.4, True)])
        self.assertEqual(choix[0][0], "a")
        self.assertEqual(choix[1][0], "b")

    def test_une_porte_prime_sur_le_score(self):
        # `b` a un meilleur score mais franchit une porte : il est rejete.
        choix = jev_prefs.choisir([("a", 0.5, True), ("b", 0.9, False)])
        self.assertEqual(choix[0][0], "a")
        self.assertEqual(choix[1][0], "b")

    def test_aucune_porte_passée_pas_de_paire(self):
        self.assertIsNone(jev_prefs.choisir([("a", 0.8, False), ("b", 0.4, False)]))

    def test_egalite_de_scores_entre_surs_ecartee(self):
        self.assertIsNone(jev_prefs.choisir([("a", 0.7, True), ("b", 0.7, True)]))

    def test_un_seul_candidat(self):
        self.assertIsNone(jev_prefs.choisir([("a", 0.9, True)]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
