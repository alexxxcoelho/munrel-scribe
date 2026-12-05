# -*- coding: utf-8 -*-
"""Tests du juge Jev : transport, packs, bornes, fixtures.

Aucun appel reseau. Le mode fixtures de `jev.py` est justement ce qui rend le
transport testable : on remplace `_envoyer` par une reponse connue, on verifie
l'ecriture puis la relecture de la fixture, et la suite tourne hors ligne.

Ce qui se teste ici n'est PAS la qualite des jugements — c'est la phase 2, sur
verite terrain. Ici on teste que la plomberie est exacte : un pack valide
passe, un pack hors bornes echoue en nommant la question, une reponse 429 est
reessayee, l'empreinte est stable et insensible a l'ordre des cles.
"""
import importlib
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chemins                # ajoute pipeline/ a sys.path
import jev


REPONSE = {
    "model": "typesafe/jev-1.13.0",
    "answers": {"meaning_preserved": {"type": "noul", "noul": 0.93}},
    "usage": {"input_tokens": 120, "output_tokens": 8, "cost": 0.00000504},
}


def _pack(nom):
    with open(os.path.join(chemins.PROMPTS, "jev", nom), encoding="utf-8") as f:
        return json.load(f)


class TestPacks(unittest.TestCase):
    def test_tous_les_packs_chargent_et_valident(self):
        for nom in ("ab.json", "ab_en.json", "absolute.json", "absolute_en.json"):
            p = _pack(nom)
            self.assertIn("questions", p, nom)
            jev.valider(p["questions"])   # ne doit pas lever

    def test_ids_attendus(self):
        self.assertEqual(
            set(_pack("ab.json")["questions"]),
            {"meaning", "hallucination", "information_loss",
             "over_editing", "obedience", "overall"})
        self.assertEqual(
            set(_pack("absolute.json")["questions"]),
            {"negation_inverted", "fact_changed", "invented_content",
             "information_lost", "obedience", "meaning_relation",
             "over_edited", "style_preserved", "disfluency_removal",
             "readability", "structure", "concision", "fault_type"})

    def test_les_deux_langues_ont_les_memes_cles(self):
        for base in ("ab", "absolute"):
            self.assertEqual(set(_pack(base + ".json")["questions"]),
                             set(_pack(base + "_en.json")["questions"]), base)

    def test_pack_fr_par_defaut(self):
        if chemins.LANG != "fr":
            self.skipTest("SCRIBE_LANG n'est pas fr")
        self.assertEqual(chemins.pack("ab.json")["language"], "fr")

    def test_pack_en_quand_scribe_lang_en(self):
        with mock.patch.dict(os.environ, {"SCRIBE_LANG": "en"}):
            c = importlib.reload(chemins)
            try:
                self.assertEqual(c.pack("ab.json")["language"], "en")
            finally:
                os.environ.pop("SCRIBE_LANG", None)
                importlib.reload(chemins)


class TestBornes(unittest.TestCase):
    def test_choice_trop_d_options(self):
        q = {"x": {"type": "choice", "instructions": "?",
                   "criteria": {"o%d" % i: None for i in range(256)}}}
        with self.assertRaises(ValueError) as ctx:
            jev.valider(q)
        self.assertIn("x", str(ctx.exception))

    def test_score_hors_bornes(self):
        for n in (1, 11):
            q = {"s": {"type": "score", "instructions": "?",
                       "criteria": ["n%d" % i for i in range(n)]}}
            with self.assertRaises(ValueError):
                jev.valider(q)

    def test_type_inconnu(self):
        with self.assertRaises(ValueError) as ctx:
            jev.valider({"z": {"type": "oui/non", "instructions": "?"}})
        self.assertIn("z", str(ctx.exception))

    def test_instructions_manquantes(self):
        with self.assertRaises(ValueError):
            jev.valider({"q": {"type": "noul"}})


class TestEmpreinte(unittest.TestCase):
    def test_stable_et_insensible_a_l_ordre(self):
        a = {"model": "m", "state": {"x": 1, "y": 2},
             "questions": {"q": {"type": "noul", "instructions": "?"}}}
        b = {"model": "m", "state": {"y": 2, "x": 1},
             "questions": {"q": {"instructions": "?", "type": "noul"}}}
        self.assertEqual(jev.empreinte(a), jev.empreinte(b))

    def test_change_avec_l_etat(self):
        a = {"model": "m", "state": "un", "questions": {"q": {"type": "noul", "instructions": "?"}}}
        b = {"model": "m", "state": "deux", "questions": {"q": {"type": "noul", "instructions": "?"}}}
        self.assertNotEqual(jev.empreinte(a), jev.empreinte(b))


class TestFixtures(unittest.TestCase):
    def test_ecriture_puis_relecture_sans_reseau(self):
        etat = {"raw": "euh bonjour", "candidate": "Bonjour."}
        questions = {"q": {"type": "noul", "instructions": "ca va ?"}}
        corps = {"model": jev.MODELE, "state": etat, "questions": questions}
        emp = jev.empreinte(corps)

        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(jev, "FIXTURES", d), \
                 mock.patch.object(jev, "_envoyer", return_value=REPONSE) as envoi:
                r1 = jev.evaluate(etat, questions)
            self.assertEqual(envoi.call_count, 1)
            self.assertFalse(r1.get("fixture", False))
            self.assertTrue(os.path.exists(os.path.join(d, emp + ".json")))

            def interdit(*a, **k):
                raise AssertionError("le reseau ne doit pas etre appele")

            with mock.patch.object(jev, "FIXTURES", d), \
                 mock.patch.object(jev, "_envoyer", side_effect=interdit):
                r2 = jev.evaluate(etat, questions)
            self.assertTrue(r2.get("fixture"))
            self.assertEqual(r2["answers"], REPONSE["answers"])


class TestReprises(unittest.TestCase):
    def test_429_puis_succes(self):
        etat = {"raw": "a"}
        questions = {"q": {"type": "noul", "instructions": "?"}}
        appels = {"n": 0}

        def flottant(*a, **k):
            appels["n"] += 1
            if appels["n"] < 3:
                raise urllib.error.HTTPError(jev.ENDPOINT, 429, "rate", {}, None)
            return REPONSE

        with mock.patch.object(jev, "FIXTURES", None), \
             mock.patch.object(jev, "_envoyer", side_effect=flottant), \
             mock.patch.object(jev.time, "sleep", lambda *_: None):
            r = jev.evaluate(etat, questions, retries=4)
        self.assertEqual(appels["n"], 3)
        self.assertEqual(r["model"], "typesafe/jev-1.13.0")

    def test_401_ne_se_repette_pas(self):
        etat = {"raw": "a"}
        questions = {"q": {"type": "noul", "instructions": "?"}}

        def refuse(*a, **k):
            raise urllib.error.HTTPError(jev.ENDPOINT, 401, "unauthorized", {}, None)

        with mock.patch.object(jev, "FIXTURES", None), \
             mock.patch.object(jev, "_envoyer", side_effect=refuse), \
             mock.patch.object(jev.time, "sleep", lambda *_: None):
            with self.assertRaises(urllib.error.HTTPError):
                jev.evaluate(etat, questions, retries=4)


class TestCle(unittest.TestCase):
    def test_variable_d_environnement_prioritaire(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}):
            self.assertEqual(jev._cle(), "sk-or-test")

    def test_fichier_ensuite(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"openrouter": "sk-or-fichier"}, f)
            chemin = f.name
        try:
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("OPENROUTER_API_KEY", None)
                os.environ.pop("JEV_API_KEY", None)
                with mock.patch.object(jev, "KEYS_PATH", chemin):
                    self.assertEqual(jev._cle(), "sk-or-fichier")
        finally:
            os.unlink(chemin)

    def test_absente_leve(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENROUTER_API_KEY", None)
            os.environ.pop("JEV_API_KEY", None)
            with mock.patch.object(jev, "KEYS_PATH", "/nonexistent/keys.json"):
                with self.assertRaises(RuntimeError):
                    jev._cle()

    def test_cout(self):
        self.assertAlmostEqual(jev.cout(REPONSE), 0.00000504)
        self.assertEqual(jev.cout({}), 0.0)
        self.assertEqual(jev.cout({"usage": {"cost": None}}), 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
