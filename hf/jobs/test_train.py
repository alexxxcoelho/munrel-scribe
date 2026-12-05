import ast
import sys
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("train.py")


def load_function(name):
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"), filename=str(SCRIPT))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    if not functions:
        raise AssertionError(f"{name} is missing from {SCRIPT.name}")
    namespace = {}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(SCRIPT), "exec"), namespace)
    return namespace[name]


class TrainingCommandTests(unittest.TestCase):
    def test_required_paths_and_overrides_are_forwarded(self):
        build_training_command = load_function("build_training_command")

        command = build_training_command(
            python=sys.executable,
            script=Path("/repo/scribe/entrainement/train.py"),
            pairs=Path("/data/selected_pairs.jsonl"),
            out=Path("/output"),
            profil="mini",
            epochs=3,
            methode="lora",
            base="example/base",
            batch=8,
            accum=1,
        )

        self.assertEqual(command, [
            sys.executable,
            "-u",
            "/repo/scribe/entrainement/train.py",
            "--pairs", "/data/selected_pairs.jsonl",
            "--out", "/output",
            "--profil", "mini",
            "--epochs", "3",
            "--methode", "lora",
            "--base", "example/base",
            "--batch", "8",
            "--accum", "1",
        ])

    def test_optional_overrides_are_omitted(self):
        build_training_command = load_function("build_training_command")

        command = build_training_command(
            python="python",
            script=Path("train.py"),
            pairs=Path("pairs.jsonl"),
            out=Path("out"),
            profil="nano",
            epochs=2,
        )

        self.assertEqual(command, [
            "python", "-u", "train.py",
            "--pairs", "pairs.jsonl",
            "--out", "out",
            "--profil", "nano",
            "--epochs", "2",
        ])


if __name__ == "__main__":
    unittest.main()
