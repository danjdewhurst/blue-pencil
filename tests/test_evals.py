import json
import unittest

from _paths import ROOT
import check

FIXTURES = sorted(p for p in (ROOT / "evals" / "fixtures").iterdir() if p.is_dir())
EXAMPLES = ROOT / "evals" / "examples"

# Fixtures whose unedited input is a correct answer: a light edit of clean
# text should come back unchanged.
INPUT_MAY_PASS = {"keep-my-voice", "plain-human"}


class TestFixtures(unittest.TestCase):
    def test_fixtures_are_well_formed(self):
        for fx in FIXTURES:
            with self.subTest(fixture=fx.name):
                self.assertTrue((fx / "input.md").exists())
                checks = json.loads((fx / "checks.json").read_text(encoding="utf-8"))
                self.assertIn("brief", checks)
                self.assertIn(checks.get("mode"), {"proofread", "light", "rewrite", "strict", "draft", "review"})
                check.load(fx)  # raises on unknown keys

    def test_examples_pass(self):
        for fx in FIXTURES:
            with self.subTest(fixture=fx.name):
                out = (EXAMPLES / (fx.name + ".md")).read_text(encoding="utf-8")
                note_path = EXAMPLES / (fx.name + ".note.md")
                note = note_path.read_text(encoding="utf-8") if note_path.exists() else None
                self.assertEqual(check.check(fx, out, note), [])

    def test_unedited_inputs_fail(self):
        for fx in FIXTURES:
            if fx.name in INPUT_MAY_PASS:
                continue
            with self.subTest(fixture=fx.name):
                self.assertNotEqual(check.check(fx, (fx / "input.md").read_text(encoding="utf-8")), [])


class TestJudgeParsing(unittest.TestCase):
    def test_last_json_array(self):
        import run

        self.assertEqual(run.last_json_array('Thinking [not json]. Final: ["a", "b"]'), ["a", "b"])
        self.assertEqual(run.last_json_array("First [\"x\"] then changed my mind: []"), [])
        self.assertIsNone(run.last_json_array("no array here"))


if __name__ == "__main__":
    unittest.main()
