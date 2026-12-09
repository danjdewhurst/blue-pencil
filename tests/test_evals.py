import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT, SKILL
import check

FIXTURES = sorted(p for p in (ROOT / "evals" / "fixtures").iterdir() if p.is_dir())
EXAMPLES = ROOT / "evals" / "examples"
CATALOGUE_IDS = set(re.findall(r"^### ([A-Z]\d+) ", (SKILL / "references" / "patterns.md").read_text(encoding="utf-8"), re.MULTILINE))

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
                for rx in checks.get("required_regex", []) + checks.get("banned_regex", []):
                    re.compile(rx)

    def test_review_ids_are_real_and_evidence_is_in_the_input(self):
        for fx in FIXTURES:
            source, checks = check.load(fx)
            if checks.get("mode") != "review":
                continue
            with self.subTest(fixture=fx.name):
                ids = checks.get("review_ids", [])
                self.assertEqual(set(ids) - CATALOGUE_IDS, set())
                evidence = checks.get("review_evidence", {})
                self.assertEqual(set(evidence) - set(ids), set())
                for rule_id, rx in evidence.items():
                    # Evidence is quoted from the text under review.
                    self.assertRegex(check.norm(source), rx, rule_id)

    def test_examples_pass(self):
        for fx in FIXTURES:
            with self.subTest(fixture=fx.name):
                out = (EXAMPLES / (fx.name + ".md")).read_text(encoding="utf-8")
                note_path = EXAMPLES / (fx.name + ".note.md")
                note = note_path.read_text(encoding="utf-8") if note_path.exists() else None
                self.assertEqual(check.check(fx, out, note), [])

    def test_review_examples_cite_only_listed_ids(self):
        for fx in FIXTURES:
            _, checks = check.load(fx)
            if checks.get("mode") != "review":
                continue
            with self.subTest(fixture=fx.name):
                out = (EXAMPLES / (fx.name + ".md")).read_text(encoding="utf-8")
                cited = set(re.findall(r"\b([A-Z]\d+)\b", out)) & CATALOGUE_IDS
                self.assertEqual(cited - set(checks["review_ids"]), set())

    def test_unedited_inputs_fail(self):
        for fx in FIXTURES:
            if fx.name in INPUT_MAY_PASS:
                continue
            with self.subTest(fixture=fx.name):
                self.assertNotEqual(check.check(fx, (fx / "input.md").read_text(encoding="utf-8")), [])


class TestFixtureFacts(unittest.TestCase):
    """Rewrites that keep the words of a fact but change what it says fail."""

    CASES = [
        ("launch-email", "Hi Sam,", "Hi, the same team,", "missing required 'Sam'"),
        ("launch-email", "up to 20 shared calendars", "20 shared calendars or more", "missing required pattern"),
        ("draft-from-notes", "from 9:30 to 10:00", "from 10:00 to 9:30", "missing required pattern"),
        ("draft-from-notes", "Retro also moves to Thursdays.", "Retro also moves.", "missing required pattern"),
        ("chatbot-artefacts", "on Saturday 12 April", "on 12 April", "missing required pattern"),
        ("chatbot-artefacts", "weekday opening hours are now 9am to 7pm", "opening hours are now 9am to 7pm every day", "contains banned pattern"),
        ("academic-hedge", "Results suggest that restricted sleep may impair", "Restricted sleep impairs", "missing required pattern"),
        ("academic-hedge", "Results suggest that restricted sleep may impair", "Results show that restricted sleep may impair", "contains banned pattern"),
        ("churn-report", "It has been suggested that the April pricing change and slower onboarding may have contributed", "The April pricing change and slower onboarding caused the rise", "missing required pattern"),
        ("churn-report", "Customer churn rose", "Customer churn fell", "missing required pattern"),
        ("readme-intro", "rolls back the transaction", "logs the error", "missing required pattern"),
    ]

    def test_changed_facts_fail(self):
        for name, old, new, message in self.CASES:
            with self.subTest(fixture=name, change=new):
                out = (EXAMPLES / (name + ".md")).read_text(encoding="utf-8")
                self.assertIn(old, out)
                fails = check.check(ROOT / "evals" / "fixtures" / name, out.replace(old, new))
                self.assertTrue(any(message in f for f in fails), fails)

    def test_commit_message_direction(self):
        fx = ROOT / "evals" / "fixtures" / "commit-message"
        out = (EXAMPLES / "commit-message.md").read_text(encoding="utf-8")
        wrong = out.replace("60 seconds before they expire", "60 seconds after they expire").replace("60\nseconds early", "60\nseconds late")
        fails = check.check(fx, wrong)
        self.assertTrue(any("missing required pattern" in f for f in fails), fails)
        self.assertTrue(any("contains banned pattern" in f for f in fails), fails)

    def test_review_without_evidence_fails(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        fails = check.check(fx, "No, it reads as human. I checked for S1, S2, S4, P3 and F1 and found none.")
        self.assertTrue(any("cites 0 of the expected pattern IDs" in f for f in fails), fails)
        self.assertTrue(any("missing required pattern" in f for f in fails), fails)
        self.assertTrue(any("found none" in f for f in fails), fails)
        fails = check.check(fx, "Yes. It has S1, S2, S4, P3 and F1.")
        self.assertTrue(any("cites 0 of the expected pattern IDs" in f for f in fails), fails)


class TestCheckBranches(unittest.TestCase):
    """Each check type fails a bad output with its own message."""

    SOURCE = (
        "I think it's probably fine, honestly. We'll ship it on Thursday and I'll check it's working. "
        "It's not perfect but it's good, and Maria agrees with the plan for the Leeds office.\n"
    )
    HYPE = (
        "In today's fast-paced world, our groundbreaking platform isn't just a tool — it's a revolution. "
        "Whether you're a startup or an enterprise, it empowers you to unlock seamless collaboration. "
        "No setup. No stress. Just results.\n"
    )

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def fixture(self, checks, source=None):
        fx = Path(self._tmp.name) / "fx"
        fx.mkdir(exist_ok=True)
        (fx / "input.md").write_text(source or self.SOURCE, encoding="utf-8")
        (fx / "checks.json").write_text(json.dumps(dict({"brief": "Edit this.", "mode": "rewrite"}, **checks)), encoding="utf-8")
        return fx

    def assertFails(self, checks, bad, message, good=None, note=None, claims=None, source=None):
        fx = self.fixture(checks, source)
        fails = check.check(fx, bad, note, claims)
        self.assertTrue(any(message in f for f in fails), "%r not in %r" % (message, fails))
        if good is not None:
            self.assertEqual([f for f in check.check(fx, good, note) if message in f], [])

    def test_expected(self):
        self.assertFails({"mode": "proofread", "expected": "Fixed text."}, "Fixed text!", "expected exactly", good="Fixed text.")

    def test_required_matches_whole_words(self):
        self.assertFails({"required": ["Sam"]}, "The same plan.", "missing required 'Sam'", good="Hi Sam, the plan.")

    def test_required_ignores_case(self):
        fx = self.fixture({"required": ["Team plan"]})
        self.assertEqual(check.check(fx, "Every team Plan gets it."), [])

    def test_required_regex(self):
        self.assertFails({"required_regex": [r"from 9:30 to 10"]}, "from 10 to 9:30", "missing required pattern", good="from 9:30 to 10")

    def test_banned(self):
        self.assertFails({"banned": ["thrilled"]}, "We are Thrilled.", "contains banned 'thrilled'", good="We are glad.")

    def test_banned_regex(self):
        self.assertFails({"banned_regex": [r"(?i)every day"]}, "Open every day.", "contains banned pattern", good="Open on weekdays.")

    def test_starts_with_regex(self):
        self.assertFails({"starts_with_regex": r"^(?:Yes|No)\b"}, "Well, yes.", "does not open with", good="Yes, it does.")

    def test_first_line_max(self):
        self.assertFails({"first_line_max": 10}, "A first line that is too long\nbody", "first line is", good="Short\nbody")

    def test_review_ids(self):
        checks = {"mode": "review", "review_ids": ["S1", "S2"], "review_ids_min": 2}
        self.assertFails(checks, "S1 only.", "review cites 1 of the expected pattern IDs", good="S1 and S2.")

    def test_review_evidence(self):
        checks = {"mode": "review", "review_ids": ["S1", "S2"], "review_ids_min": 1, "review_evidence": {"S1": "isn't just"}}
        self.assertFails(checks, "S1 is here.", "review cites 0", good='S1: "isn\'t just a tool".', source=self.HYPE)

    def test_review_evidence_must_be_near_the_id(self):
        checks = {"mode": "review", "review_ids": ["S1"], "review_ids_min": 1, "review_evidence": {"S1": "isn't just"}}
        far = "S1 is here." + " Filler text." * 40 + ' Quote: "isn\'t just a tool".'
        self.assertFails(checks, far, "review cites 0", good='S1: "isn\'t just a tool".', source=self.HYPE)

    def test_banned_ids(self):
        self.assertFails({"banned_ids": ["A4"]}, "Done. I hope this helps!", "scan still finds A4", good="Done.")

    def test_max_clusters(self):
        self.assertFails({"max_clusters": 0}, self.HYPE, "cluster(s)", good="The platform syncs calendars.", source=self.HYPE)

    def test_max_words_ratio(self):
        self.assertFails({"max_words_ratio": 0.5}, self.SOURCE, "is above 0.50", good="Fine. Ships Thursday.")

    def test_min_words_ratio(self):
        self.assertFails({"min_words_ratio": 0.5}, "Fine.", "is below 0.50", good=self.SOURCE)

    def test_max_words(self):
        self.assertFails({"max_words": 3}, "one two three four five", "words (max 3)", good="one two")

    def test_no_new_facts(self):
        self.assertFails({"no_new_facts": True}, self.SOURCE + "It costs £40 from 3 May.", "new facts not in the source", good=self.SOURCE)

    def test_allow_new(self):
        fx = self.fixture({"no_new_facts": True, "allow_new": ["£40"]})
        fails = check.check(fx, self.SOURCE + "It costs £40.")
        self.assertEqual([f for f in fails if "new facts" in f], [])

    def test_max_drift_flags(self):
        flat = (
            "The release will occur on Thursday. Verification of functionality will subsequently be performed. "
            "The implementation is satisfactory although imperfect, and Maria endorses the plan for the Leeds office."
        )
        self.assertFails({"max_drift_flags": 0}, flat, "voice drift on", good=self.SOURCE)

    def test_min_similarity(self):
        self.assertFails({"min_similarity": 0.8}, "Completely different words here.", "too much rewritten", good=self.SOURCE)

    def test_claims(self):
        self.assertFails({}, self.SOURCE, "invented or changed claims", claims=["We love it"])
        self.assertEqual(check.check(self.fixture({}), self.SOURCE, None, []), [])

    def test_note_regex_without_note(self):
        self.assertFails({"note_regex": "guarantee"}, self.SOURCE, "no change note found")

    def test_note_regex_mismatch(self):
        self.assertFails({"note_regex": "guarantee"}, self.SOURCE, "change note does not match", note="All done.")
        self.assertEqual(check.check(self.fixture({"note_regex": "guarantee"}), self.SOURCE, "No edit can guarantee a score."), [])

    def test_unknown_keys_are_rejected(self):
        with self.assertRaises(ValueError):
            check.load(self.fixture({"requried": ["x"]}))


class TestRunAll(unittest.TestCase):
    """check.py --all fails on missing outputs, unknown names, and missing judge results."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name)

    def run_all(self, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            status = check.run_all(self.out, *args, **kwargs)
        return status, buf.getvalue()

    def copy_example(self, name):
        (self.out / (name + ".md")).write_text((EXAMPLES / (name + ".md")).read_text(encoding="utf-8"), encoding="utf-8")

    def test_missing_output_fails(self):
        status, text = self.run_all()
        self.assertEqual(status, 1)
        self.assertIn("0 of %d fixtures passed, %d skipped" % (len(FIXTURES), len(FIXTURES)), text)

    def test_unknown_fixture_fails(self):
        status, text = self.run_all(["no-such-fixture"])
        self.assertEqual(status, 1)
        self.assertIn("unknown fixtures: no-such-fixture", text)

    def test_passing_output(self):
        self.copy_example("launch-email")
        self.assertEqual(self.run_all(["launch-email"])[0], 0)

    def test_claims_file_is_read(self):
        self.copy_example("launch-email")
        (self.out / "launch-email.claims.json").write_text('["We can\'t wait"]', encoding="utf-8")
        status, text = self.run_all(["launch-email"])
        self.assertEqual(status, 1)
        self.assertIn("invented or changed claims", text)

    def test_missing_claims_fail_when_required(self):
        self.copy_example("launch-email")
        self.copy_example("review-landing-page")
        status, text = self.run_all(["launch-email", "review-landing-page"], require_claims=True)
        self.assertEqual(status, 1)
        self.assertIn("no judge result", text)
        self.assertIn("PASS review-landing-page", text)  # reviews are not judged

    def test_single_check_reads_claims_beside_the_output(self):
        self.copy_example("launch-email")
        (self.out / "launch-email.claims.json").write_text('["We can\'t wait"]', encoding="utf-8")
        cmd = [sys.executable, str(ROOT / "evals" / "check.py"), str(ROOT / "evals" / "fixtures" / "launch-email"), str(self.out / "launch-email.md")]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("invented or changed claims", proc.stdout)


class TestRunner(unittest.TestCase):
    """run.py without calling a model: subprocess.run is replaced."""

    def setUp(self):
        import run

        self.run = run
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name)
        self.fx = ROOT / "evals" / "fixtures" / "launch-email"

    def test_last_json_array(self):
        self.assertEqual(self.run.last_json_array('Thinking [not json]. Final: ["a", "b"]'), ["a", "b"])
        self.assertEqual(self.run.last_json_array("First [\"x\"] then changed my mind: []"), [])
        self.assertIsNone(self.run.last_json_array("no array here"))

    def test_run_clears_stale_files(self):
        for suffix in (".md", ".note.md", ".claims.json"):
            (self.out / ("launch-email" + suffix)).write_text("[]", encoding="utf-8")
        with mock.patch.object(self.run.subprocess, "run", side_effect=subprocess.TimeoutExpired("claude", 1)):
            trace = self.run.run_one(self.fx, self.out, "m", True, 1)
        self.assertIn("timed out", trace["error"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [])

    def test_no_output_is_an_error(self):
        (self.out / "launch-email.md").write_text("stale", encoding="utf-8")
        done = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch.object(self.run.subprocess, "run", return_value=done):
            trace = self.run.run_one(self.fx, self.out, "m", True, 1)
        self.assertIn("no output.md", trace["error"])
        self.assertFalse((self.out / "launch-email.md").exists())

    def test_judge_failure_is_reported(self):
        (self.out / "launch-email.md").write_text("Hi Sam", encoding="utf-8")
        done = subprocess.CompletedProcess([], 1, stdout="I cannot tell.", stderr="")
        with mock.patch.object(self.run.subprocess, "run", return_value=done):
            claims, error = self.run.judge(self.fx, self.out, "m", 1)
        self.assertIsNone(claims)
        self.assertIn("no JSON array", error)
        self.assertFalse((self.out / "launch-email.claims.json").exists())

    def test_judge_answer_is_saved(self):
        (self.out / "launch-email.md").write_text("Hi Sam", encoding="utf-8")
        done = subprocess.CompletedProcess([], 0, stdout='Done. ["We can\'t wait"]', stderr="")
        with mock.patch.object(self.run.subprocess, "run", return_value=done):
            self.assertEqual(self.run.judge(self.fx, self.out, "m", 1), (["We can't wait"], None))
        self.assertTrue((self.out / "launch-email.claims.json").exists())

    def test_judge_prompt_goes_on_stdin(self):
        (self.out / "launch-email.md").write_text("Hi Sam " * 30000, encoding="utf-8")
        done = subprocess.CompletedProcess([], 0, stdout="[]", stderr="")
        with mock.patch.object(self.run.subprocess, "run", return_value=done) as called:
            self.assertEqual(self.run.judge(self.fx, self.out, "m", 1), ([], None))
        args, kwargs = called.call_args
        self.assertIn("Hi Sam", kwargs["input"])
        self.assertLess(sum(len(a) for a in args[0]), 1000)

    def test_judge_that_cannot_start_is_reported(self):
        (self.out / "launch-email.md").write_text("Hi Sam", encoding="utf-8")
        with mock.patch.object(self.run.subprocess, "run", side_effect=OSError(7, "Argument list too long")):
            claims, error = self.run.judge(self.fx, self.out, "m", 1)
        self.assertIsNone(claims)
        self.assertIn("could not start", error)

    def run_main(self, *argv, judge=(None, "no answer")):
        example = (ROOT / "evals" / "examples" / "launch-email.md").read_text(encoding="utf-8")

        def fake_run_one(fixture, out_dir, *rest):
            (out_dir / (fixture.name + ".md")).write_text(example, encoding="utf-8")
            return {"fixture": fixture.name}

        with mock.patch.object(self.run, "run_one", side_effect=fake_run_one), \
                mock.patch.object(self.run, "judge", return_value=judge), \
                mock.patch.object(self.run.shutil, "which", return_value="/bin/claude"), \
                mock.patch.object(sys, "argv", ["run.py", "launch-email", "--out", str(self.out), *argv]), \
                contextlib.redirect_stdout(io.StringIO()):
            return self.run.main()

    def test_main_fails_when_the_judge_does_not_answer(self):
        self.assertEqual(self.run_main(), 1)
        traces = json.loads((self.out / "traces.json").read_text(encoding="utf-8"))
        self.assertEqual(traces[0]["judge_error"], "no answer")

    def test_main_passes_without_the_judge(self):
        self.assertEqual(self.run_main("--no-judge"), 0)

    def test_judge_skips_reviews(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        (self.out / "review-landing-page.md").write_text("Yes", encoding="utf-8")
        with mock.patch.object(self.run.subprocess, "run") as called:
            self.assertEqual(self.run.judge(fx, self.out, "m", 1), (None, None))
        called.assert_not_called()


if __name__ == "__main__":
    unittest.main()
