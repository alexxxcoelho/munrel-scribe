# -*- coding: utf-8 -*-
"""Le prompt professeur compose par Python doit etre celui du golden — le meme
golden est verifie cote Rust (budgie-echo scribe_training/teacher_prompt.rs).
Stdlib pure, `python -m unittest`."""
import json
import unittest

import gen_teacher_golden as g
import spec
import spec_en


class TeacherPrompt(unittest.TestCase):
    def test_prompt_matches_golden(self):
        with open(g.GOLDEN, encoding="utf-8") as f:
            self.assertEqual(json.load(f), g.build())

    def test_rules_are_stripped_files(self):
        # Rust et Python font tous deux .strip() ; la source doit deja etre propre.
        for mod in (spec, spec_en):
            for text in [mod.CORE_RULES, mod.ITN_RULES, *mod.STYLING_RULES.values(),
                         *mod.STRUCTURE_RULES.values(), *mod.CONTEXT_RULES.values()]:
                self.assertTrue(text)
                self.assertEqual(text, text.strip())


if __name__ == "__main__":
    unittest.main()
