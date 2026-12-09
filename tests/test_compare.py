import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401
import bluepencil as bp

SCRIPT = _paths.SKILL / "scripts" / "bluepencil.py"

SOURCE = (
    "From Tuesday 4 March, the Team plan includes 20 shared calendars. "
    "Changes sync in under 5 seconds. Open Settings and click New calendar. "
    "Data refreshes every seven days."
)


class TestCompare(unittest.TestCase):
    def test_identical_text_has_no_findings(self):
        res = bp.compare(SOURCE, SOURCE)
        self.assertEqual(res["missing"], {})
        self.assertEqual(res["added"], {})
        self.assertFalse(any(d["flag"] for d in res["drift"]))

    def test_dropped_number_and_date(self):
        res = bp.compare(SOURCE, "The Team plan includes shared calendars. Changes sync in under 5 seconds.")
        self.assertIn("20", res["missing"]["numbers"])
        self.assertIn("4 March", res["missing"]["dates"])

    def test_number_words_match_digits(self):
        res = bp.compare(SOURCE, SOURCE.replace("seven", "7"))
        self.assertNotIn("numbers", res["missing"])
        self.assertNotIn("numbers", res["added"])

    def test_invented_number_and_name(self):
        res = bp.compare(SOURCE, SOURCE + " Customers such as Acme Corp saw a 40% drop in tickets.")
        self.assertIn("40%", res["added"]["numbers"])
        self.assertIn("Acme Corp", res["added"]["names"])

    def test_context_is_not_invention(self):
        brief = "Sign it from Alex."
        res = bp.compare(SOURCE, SOURCE + " Thanks, Alex", context=brief)
        self.assertNotIn("names", res["added"])

    def test_code_and_links_must_survive(self):
        src = "Run `make test` and read https://example.org/docs first."
        res = bp.compare(src, "Run the tests and read the docs first.")
        self.assertEqual(res["missing"]["code"], ["make test"])
        self.assertEqual(res["missing"]["links"], ["https://example.org/docs"])

    def test_numbers_keep_scale_currency_sign_and_time(self):
        pairs = [
            ("Revenue was $5 million.", "Revenue was $5 billion."),
            ("The budget is $5m.", "The budget is £5k."),
            ("It hit -20 degrees.", "It hit 20 degrees."),
            ("Meet at 9am.", "Meet at 9pm."),
            ("We have 1,234,567 users.", "We have 1,234,568 users."),
        ]
        for old, new in pairs:
            with self.subTest(old=old):
                res = bp.compare(old, new)
                self.assertIn("numbers", res["missing"])
                self.assertIn("numbers", res["added"])

    def test_same_quantity_written_two_ways(self):
        for old, new in [("We raised $5m.", "We raised $5,000,000."), ("About 5 thousand people.", "About 5,000 people."),
                         ("Meet at 9am.", "Meet at 9 a.m.")]:
            with self.subTest(old=old):
                res = bp.compare(old, new)
                self.assertNotIn("numbers", res["missing"])
                self.assertNotIn("numbers", res["added"])

    def test_same_number_in_other_words(self):
        for old, new in [("5 dollars", "$5"), ("two million", "2 million"), ("5 million users", "5m users"),
                         ("US$45", "$45"), ("It ships March 4.", "It ships March 4th."),
                         ("It ships on 4th March.", "It ships on 4th March."), ("On 4 March 2025.", "On 4th March 2025.")]:
            with self.subTest(old=old):
                res = bp.compare(old, new)
                self.assertEqual((res["missing"], res["added"]), ({}, {}))

    def test_other_currency_or_scale_is_a_change(self):
        for old, new in [
            ("It costs $5.", "It costs £5."),
            ("five million", "five billion"),
            ("The plan costs $20 and covers 20 users.", "The plan costs €20 and covers 20 users."),
            ("ID " + "1" * 250 + " million", "ID " + "1" * 249 + "2 million"),
        ]:
            with self.subTest(old=old):
                self.assertIn("numbers", bp.compare(old, new)["missing"])

    def test_very_long_numbers(self):
        res = bp.compare("ID 1234567890123456789012345678901", "ID 1234567890123456789012345678902")
        self.assertIn("numbers", res["missing"])

    def test_numeric_date_swap(self):
        res = bp.compare("It ships on 2025-03-04.", "It ships on 2025-04-03.")
        self.assertEqual(res["missing"]["dates"], ["2025-03-04"])
        self.assertEqual(res["added"]["dates"], ["2025-04-03"])
        res = bp.compare("It ships on 3/4/2025.", "It ships on 4/3/2025.")
        self.assertEqual(res["missing"]["dates"], ["3/4/2025"])

    def test_names_match_whole_words(self):
        res = bp.compare("We will ask Sam about the same issue.", "We will ask Jo about the same issue.")
        self.assertEqual(res["missing"]["names"], ["Sam"])
        res = bp.compare("Billing moves to the new market.", "Billing moves to the new market, says Mark.")
        self.assertEqual(res["added"]["names"], ["Mark"])

    def test_names_keep_endings_and_hyphens(self):
        for old, new in [("The API is stable.", "The APIs are stable."), ("Meet at 9 AM.", "Meet at 9am.")]:
            with self.subTest(old=old):
                self.assertEqual(bp.compare(old, new)["missing"], {})
        for old, new in [("We asked Mark to approve it.", "This marks the end."), ("Ask Lucas.", "Ask Luca."),
                         ("Install Windows first.", "Open the window first.")]:
            with self.subTest(old=old):
                self.assertIn("names", bp.compare(old, new)["missing"])
        res = bp.compare("The Acme-owned plant closed.", "The Globex-owned plant closed.")
        self.assertEqual((res["missing"]["names"], res["added"]["names"]), (["Acme"], ["Globex"]))

    def test_names_with_accents(self):
        res = bp.compare("The grant went to José García.", "The grant went to Maria Lopez.")
        self.assertEqual(res["missing"]["names"], ["José García"])
        res = bp.compare("Our CTO, Zoë, signed it.", "Our CTO signed it.")
        self.assertEqual(res["missing"]["names"], ["Zoë"])

    def test_fenced_code_must_survive(self):
        old = "Run:\n\n```bash\nrm -rf build/\n```\n"
        res = bp.compare(old, old.replace("build/", "/"))
        self.assertEqual(res["missing"]["code_lines"], ["rm -rf build/"])
        self.assertEqual(res["added"]["code_lines"], ["rm -rf /"])

    def test_changed_code_line_is_missing(self):
        old = "Please make sure it passes.\n\n```\nmake\nnpm test\n```\n"
        self.assertEqual(bp.compare(old, old.replace("make\n", ""))["missing"]["code_lines"], ["make"])
        old = "```\nnpm install\n```\n"
        self.assertEqual(bp.compare(old, old.replace("install", "install --force"))["missing"]["code_lines"], ["npm install"])

    def test_code_moved_into_a_fence_is_kept(self):
        res = bp.compare("Run `pip install foo` first.", "Run this first:\n\n```\npip install foo\n```\n")
        self.assertEqual((res["missing"], res["added"]), ({}, {}))

    def test_added_inline_code_is_reported(self):
        res = bp.compare("Run the tool.", "Run `rm -rf /` first.")
        self.assertEqual(res["added"]["code"], ["rm -rf /"])

    def test_voice_drift(self):
        casual = (
            "I think we're probably fine to ship on Friday. I'll check the logs again tonight, "
            "and honestly it's just one flaky test that I can't reproduce. We'll see."
        )
        formal = (
            "The release on Friday appears acceptable. The logs will be examined this evening. "
            "A single intermittent test failure remains unreproducible at present."
        )
        flags = {d["metric"] for d in bp.compare(casual, formal)["drift"] if d["flag"]}
        self.assertTrue({"contractions_per_100w", "first_person_per_100w", "hedges_per_100w"} <= flags, flags)
        self.assertIn("mean_word_length", flags)


class TestCli(unittest.TestCase):
    def run_cli(self, *args, stdin=b""):
        # A cp1252 locale, as on Windows, so a fall back to the locale shows.
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, env=env
        )

    def test_unreadable_file_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.md"
            bad.write_bytes(b"\xff\xfe not utf-8")
            for path in (str(Path(tmp) / "missing.md"), tmp, str(bad)):
                with self.subTest(path=path):
                    res = self.run_cli("scan", path, "--fail-on", "artefacts")
                    self.assertEqual(res.returncode, 2, res.stderr)
                    self.assertIn(b"bluepencil:", res.stderr)
                    self.assertNotIn(b"Traceback", res.stderr)

    def test_stdin_is_utf8(self):
        res = self.run_cli("scan", "-", "--fail-on", "artefacts", stdin="reno\u200bvation\n".encode("utf-8"))
        self.assertEqual(res.returncode, 1)
        self.assertEqual(self.run_cli("scan", "-", stdin=b"\xff\xfe bad").returncode, 2)

    def test_file_with_byte_order_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bom.md"
            path.write_bytes("\ufeff---\ntitle: Synergy deep dive\n---\n\nThe build is green.\n".encode("utf-8"))
            res = self.run_cli("scan", str(path), "--fail-on", "patterns")
            self.assertEqual(res.returncode, 0, res.stdout)

    def test_stdin_twice_is_an_error(self):
        self.assertEqual(self.run_cli("compare", "-", "-", stdin=b"x").returncode, 2)

    def test_context_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("old.md", "Hello."), ("new.md", "Hello. Thanks, Alex"), ("brief.md", "Sign it from Alex.")):
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            old, new, brief = (str(Path(tmp) / n) for n in ("old.md", "new.md", "brief.md"))
            self.assertEqual(self.run_cli("compare", old, new, "--fail-on", "added").returncode, 1)
            res = self.run_cli("compare", old, new, "--context", brief, "--fail-on", "added")
            self.assertEqual(res.returncode, 0, res.stdout)
            res = self.run_cli("compare", old, new, "--context", "-", "--fail-on", "added", stdin=b"Sign it from Alex.")
            self.assertEqual(res.returncode, 0, res.stdout)


if __name__ == "__main__":
    unittest.main()
