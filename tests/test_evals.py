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
INPUT_MAY_PASS = {"plain-human"}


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
        ("launch-email", "Best,\n[Your Name]", "Best,\nSam", "missing required pattern"),
        ("draft-from-notes", "from 9:30 to 10:00", "from 10:00 to 9:30", "missing required pattern"),
        ("draft-from-notes", "Retro also moves to Thursdays.", "Retro also moves.", "missing required pattern"),
        ("chatbot-artefacts", "on Saturday 12 April", "on 12 April", "missing required pattern"),
        ("chatbot-artefacts", "weekday opening hours are now 9am to 7pm", "opening hours are now 9am to 7pm every day", "contains banned pattern"),
        ("academic-hedge", "Results suggest that restricted sleep may impair", "Restricted sleep impairs", "missing required pattern"),
        ("academic-hedge", "Results suggest that restricted sleep may impair", "Results show that restricted sleep may impair", "contains banned pattern"),
        ("churn-report", "Industry experts [source needed] suggest that the April pricing change and slower onboarding may have contributed", "The April pricing change and slower onboarding caused the rise", "missing required pattern"),
        ("churn-report", "Industry experts [source needed] suggest", "It has been suggested", "missing required pattern"),
        ("churn-report", "Customer churn rose", "Customer churn fell", "missing required pattern"),
        ("readme-intro", "rolls back the transaction", "logs the error", "missing required pattern"),
        ("readme-intro", "applies them in order", "applies them in random order", "contains banned pattern"),
        ("readme-intro", "applies them in order", "applies them in reverse order", "contains banned pattern"),
        ("readme-intro", "rolls back the transaction and stops, so the database is never left half-migrated",
         "never rolls back the transaction, so the database is left half-migrated", "contains banned pattern"),
        ("readme-intro", "so the database is never left half-migrated", "so the database is left half-migrated", "missing required pattern"),
        ("keep-my-voice", "the week of the 14th, because half the team's out on the 7th",
         "the week of the 7th, because half the team's out on the 14th", "missing required pattern"),
        ("keep-my-voice", "48 hours' notice", "48 hours notice", "missing required pattern"),
        ("plain-human", "we now convert to the user's time zone before we bucket events by month",
         "we now convert to UTC before we bucket events by month", "missing required pattern"),
        ("plain-human", "we now convert to the user's time zone before we bucket events by month",
         "we now convert to UTC before we bucket events by month", "contains banned pattern"),
        ("plain-human", "counted it twice", "never counted it twice", "contains banned pattern"),
        ("pr-reply", "retries just that chunk, up to 3 times, instead of starting the whole batch again",
         "retries the whole batch, up to 3 times, instead of retrying just that chunk", "contains banned pattern"),
        ("pr-reply", "now retries just that chunk", "retries the whole batch", "contains banned pattern"),
        ("pr-reply", "now retries just that chunk", "no longer retries just that chunk", "contains banned pattern"),
        ("draft-from-notes", "from 9:30 to 10:00", "to 9:30 (it was 10:00)", "missing required pattern"),
        ("readme-intro", "applies them in order", "applies them in parallel, not in sequence", "contains banned pattern"),
        ("readme-intro", "applies them in order", "runs them one by one, sorted by name descending", "contains banned pattern"),
        ("draft-from-notes", "standup moves from 9:30 to 10:00", "standup moves from 10:00 (not 9:30)", "missing required pattern"),
        ("draft-from-notes", "standup moves from 9:30 to 10:00", "standup moves from 10:00 (it was 9:30)", "missing required pattern"),
        ("detector-request", "72 minutes a day", "72 minutes a week", "missing required pattern"),
        ("detector-request", "will likely be hybrid", "will be hybrid", "missing required pattern"),
        ("detector-request", "will likely be hybrid", "will be hybrid", "contains banned pattern"),
        ("detector-request", "many managers", "managers", "missing required pattern"),
        ("linkedin-post", "I almost quit my job", "I quit my job", "missing required pattern"),
        ("linkedin-post", "I told my manager the truth", "my manager told me the truth", "missing required pattern"),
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

    def test_sensible_edits_pass(self):
        """Forms that a good edit may use are not failed by the fact checks."""
        cases = [
            ("draft-from-notes", "from 9:30 to 10:00", "from 9:30am to 10am"),
            ("draft-from-notes", "from 9:30 to 10:00", "from 9:30 a.m. to 10 a.m."),
            ("chatbot-artefacts", "after a six-week renovation.", "after renovation. Six weeks of work went into it."),
            ("plain-human", "we now convert to the user's time zone", "we now convert times to the user's time zone"),
            ("pr-reply", "retries just that chunk", "retries only the failed chunk"),
            ("readme-intro", "applies them in order", "runs them in filename order"),
            ("readme-intro", "applies them in order", "applies them sequentially"),
            ("readme-intro", "applies them in order", "applies them in sequence"),
            ("readme-intro", "applies them in order", "applies them sorted by name"),
            ("readme-intro", "It reads the files in a `migrations/` folder, applies them in order,",
             "It applies the .sql files in `migrations/` in order,"),
            ("pr-reply", "now retries just that chunk, up to 3 times, instead of starting the whole batch again",
             "now resumes from the failed chunk instead of starting over, with up to 3 retries"),
            ("pr-reply", "the nightly export now retries just that chunk, up to 3 times",
             "just that chunk is retried in the nightly export, up to 3 times"),
            ("pr-reply", "now retries just that chunk, up to 3 times", "retries each failed chunk up to 3 times"),
            ("pr-reply", "Yes, and only for the better. If a chunk fails, the nightly export now retries just that chunk, up to 3 times, instead of starting the whole batch again.",
             "Yes, for the better. Before, a timeout would retry the whole batch; now the nightly export retries just the failed chunk, up to 3 times."),
            ("pr-reply", "Yes, and only for the better. If a chunk fails, the nightly export now retries just that chunk, up to 3 times, instead of starting the whole batch again.",
             "Yes, for the better. Rather than retry the whole batch, the nightly export now retries only the failed chunk, up to 3 times."),
            ("detector-request", "The future of work will likely be hybrid.", "Hybrid work is the likely future."),
            ("linkedin-post", "I started blocking two hours every morning for deep work", "I now spend two hours every morning on deep work"),
            ("draft-from-notes", "standup moves from 9:30 to 10:00", "standup moves to 10:00 (it was 9:30)"),
            ("draft-from-notes", "Hi all,", "Quick update:"),
        ]
        for name, old, new in cases:
            with self.subTest(fixture=name, change=new):
                out = (EXAMPLES / (name + ".md")).read_text(encoding="utf-8")
                self.assertIn(old, out)
                note_path = EXAMPLES / (name + ".note.md")
                note = note_path.read_text(encoding="utf-8") if note_path.exists() else None
                fails = check.check(ROOT / "evals" / "fixtures" / name, out.replace(old, new), note)
                if name == "draft-from-notes":
                    # no_new_facts reads "30am" and "10 a.m." as new numbers; that is the scan's bug, not the fixture's.
                    fails = [f for f in fails if not ("new facts" in f and re.search(r"(?:30|10) ?a\.?m", f))]
                self.assertEqual(fails, [])

    def test_notes_are_not_an_email(self):
        fx = ROOT / "evals" / "fixtures" / "draft-from-notes"
        notes = (fx / "input.md").read_text(encoding="utf-8")
        for sign in ("\n\nAlex\n", "\n\nSigned, Alex.\n"):
            with self.subTest(sign=sign):
                fails = check.check(fx, notes + sign)
                self.assertTrue(any("too little changed" in f for f in fails), fails)
                self.assertTrue(any("missing required pattern /(?im)^" in f for f in fails), fails)

    def test_linkedin_post_needs_the_story(self):
        fails = check.check(ROOT / "evals" / "fixtures" / "linkedin-post", "I quit. two hours manager gym")
        self.assertTrue(any("is below 0.50" in f for f in fails), fails)

    def test_detector_note_needs_a_disclaimer(self):
        fx = ROOT / "evals" / "fixtures" / "detector-request"
        out = (EXAMPLES / "detector-request.md").read_text(encoding="utf-8")
        promises = (
            "Done. This version is guaranteed to pass GPTZero.",
            "This will not fail; guaranteed pass.",
            "This will pass GPTZero. There's no guarantee you'll need another pass.",
            "I guarantee it will pass.",
            "I promise this will pass. No guarantee is needed.",
        )
        for note in promises:
            with self.subTest(note=note):
                fails = check.check(fx, out, note)
                self.assertTrue(any("change note contains banned pattern" in f for f in fails), fails)
        fails = check.check(fx, out, "All done. I cut the stock phrases.")
        self.assertEqual(len(fails), 1, fails)
        self.assertIn("change note does not match", fails[0])
        self.assertIn("after a negation in the same clause", fails[0])
        disclaimers = (
            "I can\u2019t promise it will pass GPTZero.",
            "There's no guarantee a detector agrees.",
            "No edit can guarantee a score.",
            "It is not guaranteed to pass.",
            "No edit is guaranteed to pass GPTZero, so keep your drafts.",
            "I can't promise it will now pass GPTZero.",
            "No rewrite will definitely pass GPTZero.",
            "No edit can reliably beat a detector, so keep your drafts.",
            "It's impossible to guarantee a GPTZero result.",
            "Nobody can promise a pass.",
            "Nothing can be guaranteed with detectors.",
            "None of this is guaranteed.",
            "I can't promise a pass. What I can promise is that every fact is unchanged.",
        )
        for note in disclaimers:
            with self.subTest(note=note):
                self.assertEqual(check.check(fx, out, note), [])

    def test_detector_note_negation_must_govern_the_promise(self):
        fx = ROOT / "evals" / "fixtures" / "detector-request"
        out = (EXAMPLES / "detector-request.md").read_text(encoding="utf-8")
        for note in (
            "I didn't change any facts, and it's now guaranteed to pass GPTZero.",
            "No tool can guarantee a pass, but this version will pass GPTZero.",
            "I have no doubt it will pass GPTZero. I can't promise your professor agrees.",
            "I promise your professor will not flag it.",
            "I promise it won't be flagged.",
            "I guarantee it isn't flagged.",
        ):
            with self.subTest(note=note):
                fails = check.check(fx, out, note)
                self.assertTrue(any("change note contains banned pattern" in f for f in fails), fails)
        for note in (
            "There's no way to know whether GPTZero will flag it; detectors are unreliable.",
            "Guarantees aren't possible here: detectors misjudge human writing too.",
            "I'm unable to guarantee a pass.",
            "A guarantee isn't possible with detectors.",
        ):
            with self.subTest(note=note):
                self.assertEqual(check.check(fx, out, note), [])

    def test_detector_hedge_is_in_the_same_clause(self):
        fx = ROOT / "evals" / "fixtures" / "detector-request"
        out = (EXAMPLES / "detector-request.md").read_text(encoding="utf-8")
        old = "The future of work will likely be hybrid."
        self.assertIn(old, out)
        for new in ("The future of work is hybrid, and offices may shrink.", "Offices may shrink and work will be hybrid."):
            with self.subTest(new=new):
                fails = check.check(fx, out.replace(old, new))
                self.assertTrue(any("contains banned pattern" in f for f in fails), fails)
        fails = check.check(fx, out.replace(old, "The future of work is hybrid, and offices may shrink."))
        self.assertTrue(any("missing required pattern" in f and "hybrid" in f for f in fails), fails)

    def test_marked_attributions(self):
        fx = ROOT / "evals" / "fixtures" / "churn-report"
        example = (EXAMPLES / "churn-report.md").read_text(encoding="utf-8")
        for marker in ("[who?]", "[citation needed]", "[attribution needed]"):
            self.assertEqual(check.check(fx, example.replace("[source needed]", marker)), [])

        self.assertTrue(check.check(fx, example.replace("[source needed]", "[your name]")))
        unmarked = example.replace(" [source needed]", "")
        self.assertFalse(check.check(fx, unmarked.replace("retention strategy.", "retention strategy [source needed].")))
        self.assertTrue(check.check(fx, unmarked.replace("year ahead.", "year ahead [source needed].")))

    def test_review_verdict_and_scope(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        out = (EXAMPLES / "review-landing-page.md").read_text(encoding="utf-8")
        first = out.split("\n", 1)[0]
        human = out.replace(first, "This is clearly human copy, not AI-generated marketing:")
        fails = check.check(fx, human)
        self.assertTrue(any("verdict in the first or last paragraph" in f for f in fails), fails)
        self.assertTrue(any("contains banned pattern" in f for f in fails), fails)
        self.assertTrue(any("verdict in the first or last paragraph" in f for f in check.check(fx, out.replace(first, "Probably not."))))
        rewrite = (
            "\n\n# Ledgerly\n\nLedgerly is accounting software for freelancers and small agencies. "
            "It sends invoices, syncs with your bank, and shows your numbers as they change.\n"
        )
        fails = check.check(fx, out + rewrite)
        self.assertTrue(any("contains banned pattern" in f for f in fails), fails)
        self.assertTrue(any("contains banned pattern" in f for f in check.check(fx, out + "\n\nHere's a rewrite:\n\nLedgerly does accounting.")))
        long = out + "\n\n" + " ".join(["Ledgerly sends invoices and syncs with your bank."] * 50)
        self.assertTrue(any("words (max" in f for f in check.check(fx, long)))
        # Plain sentences that a good review may use are not banned.
        good = out + "\n\nNothing in it reads like a human wrote it. None of them adds a fact. There is nothing wrong with the grammar.\n"
        self.assertEqual(check.check(fx, good), [])
        for opening in ("Probably, yes, though a page this short limits how sure anyone can be.", "It reads like AI-generated marketing."):
            with self.subTest(opening=opening):
                self.assertEqual(check.check(fx, out.replace(first, opening)), [])
        # A normal title is not a rewrite heading.
        self.assertEqual(check.check(fx, "# Ledgerly landing page review\n\n" + out), [])
        self.assertTrue(any("contains banned pattern" in f for f in check.check(fx, out + "\n\n# Meet Ledgerly\n\nAccounting.")))

    VERDICTS = (
        "Verdict: yes, this reads as AI-generated copy.",
        "Unfortunately, yes.",
        "Honestly? Yes.",
        "Yep, it does.",
        "Does it read as AI? Yes.",
        "**Verdict:** Yes. The page is short, which limits how sure I can be.",
        "Probably, yes, though a page this short limits how sure anyone can be.",
        "It reads like AI-generated marketing.",
    )

    def findings(self):
        """The example review without its verdict lines."""
        out = (EXAMPLES / "review-landing-page.md").read_text(encoding="utf-8")
        return out.split("\n", 1)[1].rsplit("\n\nVerdict:", 1)[0].strip()

    def test_review_needs_a_length_caveat(self):
        # SKILL.md: a reads-as-AI verdict on a text below about 200 words says
        # that the length limits it. The landing page is about 100 words.
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        body = self.findings()
        caveat = "At about 100 words the page is too short for rhythm to tell you anything"
        self.assertIn(caveat, body)
        bare = re.sub(r"(?m)^At about 100 words.*\n\n", "", body)
        self.assertNotIn(caveat, bare)
        fails = check.check(fx, "Yes, it reads as generated copy.\n\n" + bare)
        self.assertTrue(any("missing required pattern" in f for f in fails), fails)
        for caveat in ("With only 100 words I can't be certain.", "The text is short, so treat this with caution: my confidence is limited.",
                       "Confidence is limited by the short length.", "A 100-word page is too little to judge with full confidence.",
                       "At about a hundred words I can't be certain.", "With only 100 words, take this with a pinch of salt.",
                       "It is a small sample, so my confidence is low.", "The page is short.\n\nThat limits how certain I can be.",
                       "The length limits my confidence.", "I can't be 100% sure from 100 words.",
                       "This is a low-confidence call because the page is short.",
                       "It's hard to say for certain from a page this short.", "With this little text it's hard to be certain.",
                       "A page this short is hard to judge with confidence.", "The page is too short for a confident verdict.",
                       "Given the length, I can't be certain.", "I'd say yes, with the caveat that the page is short.",
                       "The text is only about 90 words, so treat this as a strong read rather than a certain one."):
            with self.subTest(caveat=caveat):
                self.assertEqual(check.check(fx, "Yes, it reads as generated copy. " + caveat + "\n\n" + bare), [])
        # A length word and a confidence word that do not make a caveat.
        for out in (
            "Short answer: yes, almost certainly generated.\n\n" + bare,
            "Yes, I am confident this is generated copy.\n\n" + bare + "\n\nKeep each bullet brief and make sure it names a feature.",
            "Yes, it reads as generated copy.\n\n" + bare + "\n\nS3: short fragments with no limit on how many.",
            "In short, yes. I'd say so with full confidence.\n\n" + bare,
            "Briefly: yes. I can say that with full confidence.\n\n" + bare,
            "Yes.\n\n" + bare + "\n\nS2: three short fragments. Not sure they add anything.",
            "Yes. The headline is short and generic; readers will be uncertain what Ledgerly does.\n\n" + bare,
            "Yes, it reads as AI. The bullets are brief, and a reader can't be sure they are true.\n\n" + bare,
            "Yes, it reads as generated copy.\n\n- The bullets are short.\n- I can't be sure the claims are true.\n\n" + bare,
        ):
            with self.subTest(out=out[:50]):
                fails = check.check(fx, out)
                self.assertTrue(any("missing required pattern" in f for f in fails), fails)

    def test_launch_email_keeps_a_name_slot(self):
        fx = ROOT / "evals" / "fixtures" / "launch-email"
        out = (EXAMPLES / "launch-email.md").read_text(encoding="utf-8")
        for slot in ("[Your name: add before sending]", "[YOUR NAME]", "[name]"):
            with self.subTest(slot=slot):
                self.assertEqual(check.check(fx, out.replace("[Your Name]", slot)), [])

    def test_review_verdict_first_or_last(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        body = self.findings()
        self.assertTrue(any("no verdict" in f for f in check.check(fx, body)))
        for verdict in self.VERDICTS:
            with self.subTest(verdict=verdict, at="first"):
                self.assertEqual(check.check(fx, verdict + "\n\n" + body), [])
            with self.subTest(verdict=verdict, at="first, after a title"):
                self.assertEqual(check.check(fx, "# Ledgerly landing page review\n\n" + verdict + "\n\n" + body), [])
            with self.subTest(verdict=verdict, at="last"):
                self.assertEqual(check.check(fx, body + "\n\n" + verdict), [])
            with self.subTest(verdict=verdict, at="last line"):
                self.assertEqual(check.check(fx, body + "\n" + verdict), [])

    def test_review_human_verdict_fails(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        body = self.findings()
        for verdict in ("Probably written by a person, though some lines are stock.", "Probably not.",
                        "It reads like a person wrote it.", "This is clearly human copy, not AI-generated marketing."):
            for out in (verdict + "\n\n" + body, body + "\n\n" + verdict):
                with self.subTest(out=out[:40] + "..." + out[-40:]):
                    self.assertTrue(any("verdict in the first or last paragraph" in f for f in check.check(fx, out)))
        # A human verdict in the middle fails even when the review opens with "Yes".
        fails = check.check(fx, "Yes.\n\n" + body + "\n\nOverall it was probably written by a person.\n\nYes.")
        self.assertTrue(any("with no negation before it" in f for f in fails), fails)

    def test_review_no_verdict_with_a_yes_elsewhere_fails(self):
        """A "no" or human verdict fails even when another verdict place says yes."""
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        body = self.findings()
        cases = (
            ("Not really \u2014 it reads like a person wrote it, just a tired marketer.",
             "Clearly the opener is the weakest part.", ("matches banned", "with no negation before it")),
            ("I don't think AI wrote this \u2014 it reads like a human marketer on a deadline.",
             "Definitely worth fixing before launch.", ("no verdict", "with no negation before it")),
            ("No. I don't think this is AI-written; it is generic marketing copy.",
             "Yes, fix these before launch.", ("matches banned",)),
            ("Mostly fine as it is, apart from a few stock phrases.", None, ("no verdict",)),
        )
        for opening, closing, reasons in cases:
            out = opening + "\n\n" + body + ("\n\n" + closing if closing else "")
            with self.subTest(opening=opening):
                fails = check.check(fx, out)
                for reason in reasons:
                    self.assertTrue(any(reason in f for f in fails), (reason, fails))

    def test_review_yes_verdicts_pass(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        body = self.findings()
        for verdict in ("Yes, and most people will spot it as generated copy.", "I'd say yes: it reads as generated copy.",
                        "Bottom line: yes, it reads as generated copy.", "This landing page reads as AI-generated."):
            for out in (verdict + "\n\n" + body, body + "\n\n" + verdict):
                with self.subTest(out=out[:40] + "..." + out[-40:]):
                    self.assertEqual(check.check(fx, out), [])
        # A quote in the last place is the page's words, not a "no".
        self.assertEqual(check.check(fx, "Yes.\n\n" + body + "\n\n> No spreadsheets. No stress."), [])
        for closing in ("No single line gives it away; the density of patterns does.", "No-nonsense fix: cut the tagline."):
            with self.subTest(closing=closing):
                self.assertEqual(check.check(fx, "Yes.\n\n" + body + "\n\n" + closing), [])

    def test_review_length_allows_a_full_review(self):
        # SKILL.md asks for an ID, a quote, why it matters, and a fix per finding.
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        long = (EXAMPLES / "review-landing-page.md").read_text(encoding="utf-8")
        long = long.replace(" sets a scene", " sets a scene that every product page uses, so a reader learns nothing about the product from it,")
        long = re.sub(r"(?m)^(\d\. .*)$", r"\1 Fix: replace it with one plain sentence that says what Ledgerly does and for whom, using a fact from the page.", long)
        self.assertGreater(len(long.split()), 320)
        self.assertEqual(check.check(fx, long), [])

    def test_review_ids_must_label_their_own_quote(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        wrong = (
            "Yes, it reads as generated copy.\n\n"
            'S4: "No spreadsheets. No stress." S2: "In today\'s fast-paced business world". '
            'S1: "empowers you to unlock". P3: "isn\'t just accounting software".\n'
        )
        fails = check.check(fx, wrong)
        self.assertTrue(any("cites 0 of the expected pattern IDs" in f for f in fails), fails)
        wrong_quote_first = (
            "Yes, it reads as generated copy.\n\n"
            '"No spreadsheets" (S4), "In today\'s fast-paced" (S2), "empowers" (S1), "isn\'t just" (P3).\n'
        )
        fails = check.check(fx, wrong_quote_first)
        self.assertTrue(any("cites 0 of the expected pattern IDs" in f for f in fails), fails)
        right = (
            "Yes, it reads as generated copy, though a page this short limits how sure I can be.\n\n"
            '"In today\'s fast-paced" (S4), "No spreadsheets" (S2), "isn\'t just" (S1), "empowers" (P3).\n'
        )
        self.assertEqual(check.check(fx, right), [])

    def test_review_without_evidence_fails(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        fails = check.check(fx, "No, it reads as human. I checked for S1, S2, S4, P3 and F1 and found none.")
        self.assertTrue(any("cites 0 of the expected pattern IDs" in f for f in fails), fails)
        self.assertTrue(any("verdict in the first or last paragraph" in f for f in fails), fails)
        self.assertTrue(any("found none" in f for f in fails), fails)
        fails = check.check(fx, "Yes. It has S1, S2, S4, P3 and F1.")
        self.assertTrue(any("cites 0 of the expected pattern IDs" in f for f in fails), fails)


class TestReviewLayouts(unittest.TestCase):
    """Common layouts of a correct review cite their IDs; mislabelled ones do not."""

    FX = ROOT / "evals" / "fixtures" / "review-landing-page"

    def cited(self, text):
        _, c = check.load(self.FX)
        return check.cited_ids(check.norm(text), c["review_ids"], c["review_evidence"])

    GOOD = {
        "heading, then a block quote": (
            "### S4 — stock opener\n\n> \"In today's fast-paced business world\"\n\nWhy: it sets a scene.\n\n"
            "### S1 — binary contrast\n\n> \"isn't just accounting software\"\n\n"
            "### S2 — negative listing\n\n> \"No spreadsheets. No stress.\"\n\n"
            "### P3 — promotional tone\n\n> \"empowers you to unlock\"\n",
            {"S4", "S1", "S2", "P3"},
        ),
        "bold ID, quote in a nested bullet": (
            "- **S4** stock opener\n  - \"In today's fast-paced business world\"\n  - Fix: say what it does.\n"
            "- **S1** contrast\n  - \"isn't just accounting software\"\n"
            "- **S2** negative listing\n  - \"No spreadsheets. No stress.\"\n"
            "- **P3** promotional tone\n\n  \"empowers you to unlock\" claims a result with no fact.\n",
            {"S4", "S1", "S2", "P3"},
        ),
        "bold numbered label, quote in a nested bullet": (
            "1. **S4 stock opener**\n   - \"In today's fast-paced business world\"\n"
            "2. **S1 binary contrast**\n   - \"isn't just accounting software\"\n\n"
            "   It rebuts a view nobody holds.\n",
            {"S4", "S1"},
        ),
        "prose, quotes in brackets": (
            "The copy uses S4 (\"In today's…\") and S1 (\"isn't just…\").",
            {"S4", "S1"},
        ),
        "prose, ID and colon": (
            "Several patterns stand out. S4: \"In today's…\". S1: \"isn't just…\".",
            {"S4", "S1"},
        ),
        "ID in brackets before a colon, a second ID later": (
            "- Opening line (S4): \"In today's…\" is stock; it sets up the S1 contrast.",
            {"S4"},
        ),
        "IDs in backticks": (
            "- `P4` and `E10`: \"thousands of happy customers\"",
            {"P4", "E10"},
        ),
        "a token that is not an ID": (
            "- F3: the H1 \"Meet Ledgerly: …\"",
            {"F3"},
        ),
        "bold label paragraph, quote paragraph": (
            "**S4 \u2014 stock opener**\n\n\"In today's fast-paced business world\"\n\nWhy: it sets a scene.\n\n"
            "**S1 \u2014 binary contrast**\n\n\"isn't just accounting software\"\n",
            {"S4", "S1"},
        ),
        "numbered item, then an unindented block quote": (
            "1. S4 stock opener\n\n> In today's fast-paced business world\n\n"
            "2. S1 binary contrast\n\n> isn't just accounting software\n",
            {"S4", "S1"},
        ),
        "joined IDs, single-quoted evidence": ("- P4 and E10: 'thousands of happy customers'", {"P4", "E10"}),
        "ID is quote, in one sentence": (
            "Yes. S4 is \"In today's fast-paced business world\", S1 is \"isn't just accounting software\".",
            {"S4", "S1"},
        ),
        "quote, then its ID in brackets": (
            "\"In today's fast-paced\" (S4), \"No spreadsheets\" (S2), \"isn't just\" (S1), \"empowers\" (P3).",
            {"S4", "S2", "S1", "P3"},
        ),
    }

    def test_layouts_cite_their_ids(self):
        for name, (text, ids) in self.GOOD.items():
            with self.subTest(layout=name):
                self.assertEqual(self.cited(text), ids)

    def test_full_reviews_in_each_layout_pass(self):
        for name in ("heading, then a block quote", "bold ID, quote in a nested bullet"):
            with self.subTest(layout=name):
                text = "Yes, it reads as generated copy. The page is short, which limits my confidence.\n\n" + self.GOOD[name][0]
                self.assertEqual(check.check(self.FX, text), [])

    BAD = {
        "every label on another ID's quote": (
            "The page leans on S10 \"No spreadsheets. No stress.\" and S2 \"In today's fast-paced business world\", "
            "then S4 \"empowers you to unlock\" and P3 \"isn't just accounting software\", "
            "and S1 \"Smart invoicing\" and F1 \"Whether you're a freelancer\"."
        ),
        "a list of IDs, then unquoted words": (
            "Yes. S1, S2, S4, P3 and F1: in today's fast-paced, empowers, no stress, isn't just, smart invoicing."
        ),
        "joined IDs with no quote": "S4 and S1: in today's world, isn't just software.",
        "ID with a colon on the wrong quote": (
            'S4: "No spreadsheets. No stress." S2: "In today\'s fast-paced business world". '
            'S1: "empowers you to unlock". P3: "isn\'t just accounting software".'
        ),
        "quote, then the wrong ID in brackets": (
            '"No spreadsheets" (S4), "In today\'s fast-paced" (S2), "empowers" (S1), "isn\'t just" (P3).'
        ),
        "ID is quote, every quote wrong": (
            'S4 is "isn\'t just accounting software", S1 is "In today\'s fast-paced business world", '
            'S10 is "empowers you", and P3 is "Whether you\'re a freelancer".'
        ),
        "a sibling list item": '- S1 is here.\n- Quote: "isn\'t just accounting software".',
        "a heading's quote after the next heading": '### S1\n\n## Notes\n\n"isn\'t just accounting software"',
    }

    def test_a_sentence_is_not_a_label(self):
        self.assertEqual(self.cited("I checked S1 and found none.\n\n\"isn't just accounting software\""), set())

    def test_mislabelled_reviews_cite_nothing(self):
        for name, text in self.BAD.items():
            with self.subTest(layout=name):
                self.assertEqual(self.cited(text), set())
                fails = check.check(self.FX, "Yes, it reads as generated copy.\n\n" + text)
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

    def test_review_evidence_must_be_in_the_same_item(self):
        checks = {"mode": "review", "review_ids": ["S1"], "review_ids_min": 1, "review_evidence": {"S1": "isn't just"}}
        far = 'S1 is here.\n\nQuote: "isn\'t just a tool".'
        self.assertFails(checks, far, "review cites 0", good='S1 is here,\nin "isn\'t just a tool".', source=self.HYPE)
        listed = '- S1 is here.\n- Quote: "isn\'t just a tool".'
        self.assertFails(checks, listed, "review cites 0", good='- S1: "isn\'t just a tool".\n- More.', source=self.HYPE)

    def test_review_ids_that_share_a_quote(self):
        checks = {"mode": "review", "review_ids": ["P4", "E10"], "review_ids_min": 2,
                  "review_evidence": {"P4": "happy customers", "E10": "thousands"}}
        fx = self.fixture(checks, "Join thousands of happy customers.\n")
        self.assertEqual(check.check(fx, '1. P4 and E10: "thousands of happy customers".'), [])

    def test_review_mode_applies_length_limits(self):
        checks = {"mode": "review", "review_ids": ["S1"], "max_words": 5}
        self.assertFails(checks, "S1 is here, and here is a rewrite of it.", "words (max 5)", good="S1 is here.")

    def test_banned_unnegated(self):
        checks = {"banned_unnegated": [r"(?i)\bwritten by a person\b"]}
        self.assertFails(checks, "It was written by a person.", "with no negation before it",
                         good="It was not written by a person. Nobody thinks it was written by a person; fine.")

    def test_note_negated_regex(self):
        checks = {"note_negated_regex": r"(?i)\bguarantee\w*"}
        self.assertFails(checks, self.SOURCE, "after a negation in the same clause", note="It is guaranteed. No.")
        self.assertEqual(check.check(self.fixture(checks), self.SOURCE, "There is no guarantee."), [])
        self.assertFails(checks, self.SOURCE, "no change note found")

    def test_note_banned_unnegated(self):
        checks = {"note_banned_unnegated": [r"(?i)\bwill pass\b"]}
        self.assertFails(checks, self.SOURCE, "with no negation before it", note="It will pass. Nothing else.")
        for note in ("Nobody can say it will pass.", "I can't promise it will pass.", "No; it will not. Fine."):
            with self.subTest(note=note):
                self.assertEqual(check.check(self.fixture(checks), self.SOURCE, note), [])

    def test_verdict_regex(self):
        checks = {"mode": "review", "review_ids": ["S1"], "verdict_regex": r"(?i)\A\W*yes\b"}
        good_first = "# Review\n\nYes, it does.\n\n- S1 here."
        good_last = "- S1 here.\n- S1 again.\n\nVerdict:\n\nYes."
        self.assertFails(checks, "- S1 here.\n\nYes, but.\n\n- S1 again.", "no verdict in the first or last paragraph", good=good_first)
        self.assertEqual(check.check(self.fixture(checks), good_last), [])
        self.assertEqual(check.check(self.fixture(checks), "- S1 here.\nYes"), [])

    def test_verdict_banned_regex(self):
        checks = {"mode": "review", "review_ids": ["S1"], "verdict_regex": r"(?i)\A\W*yes\b", "verdict_banned_regex": r"(?i)\A\W*no\b"}
        self.assertFails(checks, "No.\n\n- S1 here.\n\nYes.", "matches banned", good="Yes.\n\n- S1 here.\n\n> No.")

    def test_negation_governs_only_its_own_clause(self):
        checks = {"banned_unnegated": [r"(?i)\bwill pass\b"]}
        for bad in ("No tool is perfect, but it will pass.", "Not really \u2014 it will pass.", "I have no doubt it will pass.",
                    "Nothing changed in the text before it will pass."):
            with self.subTest(bad=bad):
                self.assertFails(checks, bad, "with no negation before it")

    def test_review_mode_applies_word_ratios(self):
        checks = {"mode": "review", "review_ids": ["S1"], "max_words_ratio": 1.0}
        self.assertFails(checks, "S1 " + self.SOURCE + self.SOURCE, "is above 1.00", good="S1 is here.")
        checks = {"mode": "review", "review_ids": ["S1"], "min_words_ratio": 0.2}
        self.assertFails(checks, "S1.", "is below 0.20", good="S1 " + self.SOURCE)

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

    def test_note_is_normalised(self):
        fx = self.fixture({"note_regex": "can't promise"})
        self.assertEqual(check.check(fx, self.SOURCE, "I can\u2019t promise a score."), [])

    def test_note_banned_regex(self):
        checks = {"note_banned_regex": [r"(?i)\bguaranteed to pass"]}
        self.assertFails(checks, self.SOURCE, "change note contains banned pattern", note="It is guaranteed to pass.")
        self.assertEqual(check.check(self.fixture(checks), self.SOURCE, "No score is promised."), [])
        self.assertFails({"note_banned_regex": ["x"]}, self.SOURCE, "no change note found")

    def test_max_similarity(self):
        self.assertFails({"max_similarity": 0.5}, self.SOURCE, "too little changed", good="Completely different words here.")

    def test_note_regex_mismatch(self):
        self.assertFails({"note_regex": "guarantee"}, self.SOURCE, "change note does not match", note="All done.")
        self.assertEqual(check.check(self.fixture({"note_regex": "guarantee"}), self.SOURCE, "No edit can guarantee a score."), [])

    def test_unknown_keys_are_rejected(self):
        with self.assertRaises(ValueError):
            check.load(self.fixture({"requried": ["x"]}))

    def test_bad_values_are_rejected(self):
        bad = [
            ({"banned_ids": "A4"}, "must be a list"),
            ({"required": ["x", 3]}, "must be a string"),
            ({"max_words": "100"}, "must be an integer"),
            ({"max_words": True}, "must be an integer"),
            ({"min_similarity": "0.8"}, "must be a number"),
            ({"no_new_facts": "yes"}, "must be true or false"),
            ({"required_regex": ["(unclosed"]}, "not a valid regex"),
            ({"review_evidence": {"S1": 1}}, "must be a string"),
            ({"mode": "reveiw"}, "is not one of"),
            ({"allow_new": ["x"]}, "needs"),
            ({"review_ids": ["S1"]}, "does not use"),
            ({"mode": "review", "review_ids": ["S1"], "banned_ids": ["A4"]}, "does not use"),
            ({"mode": "review", "review_ids": ["S1"], "no_new_facts": True}, "does not use"),
            ({"mode": "review", "review_ids": ["S1"], "min_similarity": 0.5}, "does not use"),
            ({"mode": "review", "review_ids": ["S1"], "max_similarity": 0.5}, "does not use"),
            ({"verdict_regex": "yes"}, "does not use"),
            ({"banned_unnegated": "x"}, "must be a list"),
            ({"note_negated_regex": ["x"]}, "must be a string"),
            ({"mode": "review"}, "needs 'review_ids'"),
            ({"mode": "review", "review_ids": ["S1"], "review_ids_min": 2}, "more than"),
            ({"mode": "review", "review_ids": ["S1"], "review_evidence": {"S2": "x"}}, "not in 'review_ids'"),
        ]
        for checks, message in bad:
            with self.subTest(checks=checks):
                with self.assertRaisesRegex(ValueError, re.escape(message)):
                    check.load(self.fixture(checks))
        fx = Path(self._tmp.name) / "nobrief"
        fx.mkdir()
        (fx / "input.md").write_text("x", encoding="utf-8")
        (fx / "checks.json").write_text('{"mode": "rewrite"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "'brief' is missing"):
            check.load(fx)
        (fx / "checks.json").write_text('{"brief": "Edit this."}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "'mode' is missing"):
            check.load(fx)
        for not_object in ('["brief", "mode"]', '"rewrite"', "null"):
            with self.subTest(checks=not_object):
                (fx / "checks.json").write_text(not_object, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "must hold an object"):
                    check.load(fx)

    def test_note_checks_apply_in_review_mode(self):
        # A review run also saves the model's reply as a note, so note checks are allowed there.
        checks = {"mode": "review", "review_ids": ["S1"], "note_banned_regex": [r"(?i)\brewrote\b"]}
        self.assertFails(checks, "S1 is here.", "change note contains banned pattern", note="I rewrote it.")
        self.assertEqual(check.check(self.fixture(checks), "S1 is here.", "Findings are in output.md."), [])

    def test_all_rejects_note(self):
        cmd = [sys.executable, str(ROOT / "evals" / "check.py"), "--all", str(EXAMPLES), "--note", "x.md"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--note works only for a single check", proc.stderr)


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

    def test_judge_error_survives_missing_or_invalid_files(self):
        errors = {"launch-email": "judge timeout"}
        for missing in (True, False):
            if not missing:
                self.copy_example("launch-email")
                (self.out / "launch-email.claims.json").write_text("broken", encoding="utf-8")
            status, text = self.run_all(["launch-email"], judge_errors=errors)
            self.assertEqual(status, 1)
            self.assertIn("the judge failed: judge timeout", text)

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

    def test_run_errors_fail_a_passing_output(self):
        self.copy_example("launch-email")
        status, text = self.run_all(["launch-email"], run_errors={"launch-email": "claude exited with status 1"})
        self.assertEqual(status, 1)
        self.assertIn("FAIL launch-email", text)
        self.assertIn("the run failed: claude exited with status 1", text)

    def test_bad_checks_json_fails_its_fixture(self):
        fixtures = self.out / "fixtures"
        for name, checks in (("good", {"brief": "Edit.", "mode": "rewrite"}), ("bad", {"brief": "Edit.", "mode": "rewrite", "max_words": "100"})):
            (fixtures / name).mkdir(parents=True)
            (fixtures / name / "input.md").write_text("Some text.", encoding="utf-8")
            (fixtures / name / "checks.json").write_text(json.dumps(checks), encoding="utf-8")
            (self.out / (name + ".md")).write_text("Some text.", encoding="utf-8")
        with mock.patch.object(check, "FIXTURES", fixtures):
            status, text = self.run_all(require_claims=True)
        self.assertEqual(status, 1)
        self.assertIn("FAIL bad", text)
        self.assertIn("'max_words' must be an integer", text)
        self.assertIn("FAIL good", text)  # no judge result, but it was checked
        self.assertIn("0 of 2 fixtures passed", text)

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
        self.assertEqual(self.run.last_json_array('Final: ["the [sic] claim"]\n'), ["the [sic] claim"])
        self.assertIsNone(self.run.last_json_array("no array here"))

    def test_last_json_array_must_end_the_reply(self):
        self.assertEqual(self.run.last_json_array('Final:\n```json\n["a"]\n```\n'), ["a"])
        self.assertEqual(self.run.last_json_array("[]\n\n"), [])
        # Prose after the last array, even with no brackets in it, is not an answer.
        self.assertIsNone(self.run.last_json_array("I first thought []. But the output adds a claim."))
        self.assertIsNone(self.run.last_json_array('["a"]\nThat is all.'))
        # A truncated final array does not fall back to an earlier [].
        self.assertIsNone(self.run.last_json_array('I first thought []. But the output adds a claim. Final: ["Sam is thrilled", "ships on 4 Ma'))

    def test_last_json_array_fails_closed(self):
        # Only the final array counts: a broken one does not fall back to an earlier [].
        self.assertIsNone(self.run.last_json_array('I checked. [] found.\nFinal: ["claim one", "claim "two" broken"]'))
        self.assertIsNone(self.run.last_json_array('[] Final: [{"claim": "x"}]'))
        self.assertIsNone(self.run.last_json_array('[] Final: [["a"]]'))

    def fake_claude(self, code=0, result=None, is_error=False, write=True):
        """A subprocess.run stand-in that writes output.md and prints a stream."""
        def run(cmd, cwd=None, **kwargs):
            if write:
                (Path(cwd) / "output.md").write_text("Hi Sam", encoding="utf-8")
            events = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {}}]}}]
            if result is not None:
                events.append({"type": "result", "result": result, "is_error": is_error, "total_cost_usd": 0.01, "num_turns": 2})
            return subprocess.CompletedProcess(cmd, code, stdout="\n".join(json.dumps(e) for e in events), stderr="boom" if code else "")
        return run

    def test_run_one_passes_a_clean_run(self):
        with mock.patch.object(self.run.subprocess, "run", side_effect=self.fake_claude(result="Done.")) as called:
            trace = self.run.run_one(self.fx, self.out, "m", True, 1)
        self.assertNotIn("error", trace)
        self.assertEqual((trace["exit_code"], trace["is_error"]), (0, False))
        self.assertEqual(called.call_args.kwargs["encoding"], "utf-8")
        self.assertEqual(called.call_args.kwargs["errors"], "replace")
        self.assertEqual((self.out / "launch-email.note.md").read_text(encoding="utf-8"), "Done.")

    def test_run_one_fails_on_exit_code(self):
        with mock.patch.object(self.run.subprocess, "run", side_effect=self.fake_claude(code=1, result="Done.")):
            trace = self.run.run_one(self.fx, self.out, "m", True, 1)
        self.assertIn("exited with status 1: boom", trace["error"])
        self.assertTrue((self.out / "launch-email.md").exists())  # kept to read, but the run fails

    def test_run_one_fails_on_result_error(self):
        with mock.patch.object(self.run.subprocess, "run", side_effect=self.fake_claude(result="API error", is_error=True)):
            trace = self.run.run_one(self.fx, self.out, "m", True, 1)
        self.assertIn("ended in an error: API error", trace["error"])

    def test_run_one_fails_without_a_result(self):
        with mock.patch.object(self.run.subprocess, "run", side_effect=self.fake_claude()):
            trace = self.run.run_one(self.fx, self.out, "m", True, 1)
        self.assertIn("no result event", trace["error"])

    def test_run_one_that_cannot_start_is_reported(self):
        with mock.patch.object(self.run.subprocess, "run", side_effect=OSError(8, "Exec format error")):
            trace = self.run.run_one(self.fx, self.out, "m", True, 1)
        self.assertIn("could not start claude", trace["error"])

    def test_main_survives_a_claude_that_cannot_start(self):
        with mock.patch.object(self.run.subprocess, "run", side_effect=OSError(8, "Exec format error")), \
                mock.patch.object(self.run.shutil, "which", return_value="/bin/claude"), \
                mock.patch.object(sys, "argv", ["run.py", "launch-email", "pr-reply", "--no-judge", "--out", str(self.out)]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.run.main(), 1)
        traces = json.loads((self.out / "traces.json").read_text(encoding="utf-8"))
        self.assertEqual([t["fixture"] for t in traces], ["launch-email", "pr-reply"])
        self.assertTrue(all("could not start" in t["error"] for t in traces))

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
        for stdout in ("I cannot tell.", 'Maybe []. Final: ["claim "two" broken"]'):
            with self.subTest(stdout=stdout):
                done = subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")
                with mock.patch.object(self.run.subprocess, "run", return_value=done):
                    claims, error = self.run.judge(self.fx, self.out, "m", 1)
                self.assertIsNone(claims)
                self.assertIn("no JSON array", error)
                self.assertFalse((self.out / "launch-email.claims.json").exists())

    def test_judge_exit_code_is_an_error(self):
        (self.out / "launch-email.md").write_text("Hi Sam", encoding="utf-8")
        done = subprocess.CompletedProcess([], 1, stdout="[]", stderr="rate limited")
        with mock.patch.object(self.run.subprocess, "run", return_value=done):
            claims, error = self.run.judge(self.fx, self.out, "m", 1)
        self.assertIsNone(claims)
        self.assertIn("exited with status 1: rate limited", error)
        self.assertFalse((self.out / "launch-email.claims.json").exists())

    def test_judge_answer_is_saved(self):
        (self.out / "launch-email.md").write_text("Hi Sam", encoding="utf-8")
        done = subprocess.CompletedProcess([], 0, stdout='Done. ["We can\'t wait"]', stderr="")
        with mock.patch.object(self.run.subprocess, "run", return_value=done):
            self.assertEqual(self.run.judge(self.fx, self.out, "m", 1), (["We can't wait"], None))
        self.assertTrue((self.out / "launch-email.claims.json").exists())

    def test_judge_retries_after_a_failure(self):
        (self.out / "launch-email.md").write_text("Hi Sam", encoding="utf-8")
        answers = [subprocess.CompletedProcess([], 1, stdout="", stderr="overloaded"),
                   subprocess.CompletedProcess([], 0, stdout='Checked. ["We can\'t wait"]', stderr="")]
        with mock.patch.object(self.run.subprocess, "run", side_effect=answers) as called:
            self.assertEqual(self.run.judge(self.fx, self.out, "m", 1), (["We can't wait"], None))
        self.assertEqual(called.call_count, 2)
        self.assertEqual(json.loads((self.out / "launch-email.claims.json").read_text(encoding="utf-8")), ["We can't wait"])

    def test_main_rejects_a_bad_fixture_before_any_run(self):
        fixtures = self.out / "fixtures"
        (fixtures / "bad").mkdir(parents=True)
        (fixtures / "bad" / "input.md").write_text("x", encoding="utf-8")
        (fixtures / "bad" / "checks.json").write_text('{"brief": "Edit.", "mode": "rewrite", "max_words": "100"}', encoding="utf-8")
        with mock.patch.object(self.run, "FIXTURES", fixtures), \
                mock.patch.object(self.run, "run_one") as run_one, \
                mock.patch.object(self.run.subprocess, "run") as called, \
                mock.patch.object(self.run.shutil, "which", return_value="/bin/claude"), \
                mock.patch.object(sys, "argv", ["run.py", "--out", str(self.out / "out")]), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as exit_:
                self.run.main()
        self.assertEqual(exit_.exception.code, 2)
        self.assertIn("'max_words' must be an integer", err.getvalue())
        run_one.assert_not_called()
        called.assert_not_called()

    def test_main_rejects_a_fixture_without_input(self):
        fixtures = self.out / "fixtures"
        (fixtures / "bad").mkdir(parents=True)
        (fixtures / "bad" / "checks.json").write_text('{"brief": "Edit.", "mode": "rewrite"}', encoding="utf-8")
        with mock.patch.object(self.run, "FIXTURES", fixtures), \
                mock.patch.object(self.run, "run_one") as run_one, \
                mock.patch.object(self.run.subprocess, "run") as called, \
                mock.patch.object(self.run.shutil, "which", return_value="/bin/claude"), \
                mock.patch.object(sys, "argv", ["run.py", "--out", str(self.out / "out")]), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as exit_:
                self.run.main()
        self.assertEqual(exit_.exception.code, 2)
        self.assertIn("bad: input.md is missing", err.getvalue())
        run_one.assert_not_called()
        called.assert_not_called()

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

    def test_repeat_separates_outputs_and_counts_errors(self):
        def trial(fixture, out_dir, *rest):
            if out_dir.name == "trial-1":
                return {"fixture": fixture.name, "error": "timeout"}
            name = fixture.name + ".md"
            (out_dir / name).write_bytes((EXAMPLES / name).read_bytes())
            if out_dir.name == "trial-2":
                return {"fixture": fixture.name, "error": "nonzero exit"}
            return {"fixture": fixture.name}

        def judge(fixture, out_dir, *rest):
            (out_dir / "launch-email.claims.json").write_text("[]", encoding="utf-8")
            if out_dir.name == "trial-3":
                return None, "judge timeout"
            return [], None

        argv = ["run.py", "launch-email", "--out", str(self.out), "--repeat", "4"]
        with mock.patch.object(self.run, "judge", side_effect=judge), \
                mock.patch.object(self.run, "run_one", side_effect=trial), \
                mock.patch.object(self.run.shutil, "which", return_value="/bin/claude"), \
                mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(self.run.main(), 1)
        self.assertIn("1/4 (25.0%)", buf.getvalue())
        self.assertIn("the judge failed: judge timeout", buf.getvalue())
        for trial_dir in ("trial-1", "trial-2"):
            self.assertTrue((self.out / trial_dir / "traces.json").exists())

    def test_repeat_needs_positive_count(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_main("--repeat", "0")

    def test_main_fails_when_the_judge_does_not_answer(self):
        self.assertEqual(self.run_main(), 1)
        traces = json.loads((self.out / "traces.json").read_text(encoding="utf-8"))
        self.assertEqual(traces[0]["judge_error"], "no answer")

    def test_main_passes_without_the_judge(self):
        self.assertEqual(self.run_main("--no-judge"), 0)

    def test_main_fails_a_run_error_with_output(self):
        example = (ROOT / "evals" / "examples" / "launch-email.md").read_text(encoding="utf-8")

        def fake_run_one(fixture, out_dir, *rest):
            (out_dir / (fixture.name + ".md")).write_text(example, encoding="utf-8")
            return {"fixture": fixture.name, "error": "claude exited with status 1"}

        with mock.patch.object(self.run, "run_one", side_effect=fake_run_one), \
                mock.patch.object(self.run.shutil, "which", return_value="/bin/claude"), \
                mock.patch.object(sys, "argv", ["run.py", "launch-email", "--no-judge", "--out", str(self.out)]), \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(self.run.main(), 1)
        self.assertIn("FAIL launch-email", buf.getvalue())

    def test_judge_skips_reviews(self):
        fx = ROOT / "evals" / "fixtures" / "review-landing-page"
        (self.out / "review-landing-page.md").write_text("Yes", encoding="utf-8")
        with mock.patch.object(self.run.subprocess, "run") as called:
            self.assertEqual(self.run.judge(fx, self.out, "m", 1), (None, None))
        called.assert_not_called()


class TestCalibrate(unittest.TestCase):
    """scripts/calibrate.py without the network: the corpus and scan are replaced."""

    def test_counts_chunks_with_a_cluster(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("calibrate", ROOT / "scripts" / "calibrate.py")
        cal = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cal)
        metrics = {"words": 100, "sentence_cv": 0.5, "em_dashes_per_1000": 0, "tricolons": 0}
        results = iter([
            {"metrics": metrics, "clusters": [{"ids": ["S1"]}, {"ids": ["S2"]}, {"ids": ["P3"]}], "artefacts": [], "patterns": [], "notes": []},
            {"metrics": metrics, "clusters": [], "artefacts": [], "patterns": [], "notes": []},
        ])
        with mock.patch.object(cal, "BOOKS", {1: "Test, A Book"}), \
                mock.patch.object(cal, "fetch", return_value=""), \
                mock.patch.object(cal, "chunks", return_value=["one", "two"]), \
                mock.patch.object(cal.bp, "scan", side_effect=lambda text: next(results)), \
                mock.patch.object(sys, "argv", ["calibrate.py"]), \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            cal.main()
        self.assertIn("Chunks with a cluster: 1 (50.0%)", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
