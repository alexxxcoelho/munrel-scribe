# -*- coding: utf-8 -*-
"""Golden du prompt professeur complet (SYSTEM + regles + reglages), partage
entre Python (spec.py / spec_en.py) et Rust (munrel `scribe prepare`,
budgie-echo/src-tauri/src/scribe_training/teacher_prompt.rs).

    python3 scribe/pipeline/gen_teacher_golden.py --write   # regenere golden.json
    python3 scribe/pipeline/gen_teacher_golden.py           # verifie (exit 1 si derive)

Deux combos par langue suffisent : le defaut, et une combo qui touche les trois
axes non-defaut. Si un cote change une regle sans l'autre, son test devient rouge.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import spec  # noqa: E402
import spec_en  # noqa: E402

GOLDEN = os.path.join(HERE, "..", "prompts", "teacher", "golden.json")
COMBOS = [("semi-formal", "prose", "general"), ("formal", "lists", "email")]


def build():
    out = {}
    for lang, mod in (("fr", spec), ("en", spec_en)):
        out[lang] = {
            "%s/%s/%s" % combo: mod.SYSTEM + "\n\n" + mod.teacher_prompt(*combo)
            for combo in COMBOS
        }
    return out


def main(argv):
    current = build()
    if "--write" in argv:
        with open(GOLDEN, "w", encoding="utf-8", newline="\n") as f:
            json.dump(current, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print("ecrit", GOLDEN)
        return 0
    with open(GOLDEN, encoding="utf-8") as f:
        golden = json.load(f)
    if golden != current:
        print("DERIVE : le prompt professeur ne correspond plus a golden.json")
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
