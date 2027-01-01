import errno
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import _paths
from _support import run_cli
import bluepencil as bp

SCRIPT = _paths.SKILL / "scripts" / "bluepencil.py"

# One sentence that should trigger each phrase rule. A new rule needs a line
# here, and test_every_rule_has_a_sample fails until it has one.
SAMPLES = {
    "P1": "The merger plays a pivotal role in the region.",
    "P2": "Sales rose in March, highlighting the team's resilience.",
    "P3": "The hotel is nestled in the heart of the old town.",
    "P5": "The implications are significant.",
    "P6": "The new build is significantly faster.",
    "P7": "Data is the new oil.",
    "P8": "Despite these challenges, the club continues to grow.",
    "E1": "Experts agree that the policy failed.",
    "E2": "Her early life is not documented, suggesting she valued privacy.",
    "E3": "The firm has been associated with several projects.",
    "E5": "Upon closer inspection, the figures do not add up.",
    "E6": "The data tells us that customers are leaving.",
    "W2": "We need to adapt to the regulatory landscape.",
    "W3": "Let's circle back on this next week.",
    "W4": "The building serves as a reminder of the past.",
    "W5": "We discussed the implementation of the new policy.",
    "W6": "It is important to note that the meeting moved.",
    "W7": "The bill passed. Interestingly, nobody objected.",
    "W8": "The change may potentially affect older users.",
    "S1": "It's not just a tool, it's a mindset.",
    "S2": "No setup. No friction. Just results.",
    "S3": "We ship every day. Every. Single. Day.",
    "S4": "Here's the thing: the cache was stale.",
    "S5": "We cut the price in half. The result? Sales doubled.",
    "S6": "Don't get me wrong, the plan has merits.",
    "S7": "The roadmap slipped. Honestly? It was always too long.",
    "S8": "In conclusion, the project went well.",
    "S9": "We kept going, and that's what matters.",
    "S10": "Burnout is a systems failure.\nAgree?",
    "S11": "There are three reasons this matters.",
    "S12": "The plan is cheap. Moreover, it is fast.",
    "S13": "On one hand it is cheap; on the other hand it is slow.",
    "F1": "- **Speed:** Speed improves.",
    "F3": "## Key Takeaways",
    "F5": "- 🚀 Launch day",
    "F7": "Config → validated → cached.",
}

# Ordinary sentences that must not trigger anything.
CLEAN = [
    "The parser rejects a renamed column at build time.",
    "The truth isn't out there.",
    "In an era often forgotten, the mill closed.",
    "The new build is significantly faster\nthan the old one.",
    "I think we should probably push the release to Thursday.",
    "She was the first person to cross the glacier alone.",
    "Run the tests, read the log, and fix the first failure.",
    "In order to reproduce the bug, open the export page twice.",
    "The landscape architect planted oaks along the river.",
    "Navigate to Settings and click Save.",
    "The new build is significantly faster than the old one.",
    "It is not the cost but the delay that worries me.",
    # Offers between people in a real email are not chatbot scaffolding.
    "Would you like me to bring the projector on Thursday?",
    "Let me know if you would like a lift from the station.",
    "I'd be happy to help with the setup too.",
    "Let me know if you need any more information.",
    "Would you like me to include the slides in the pack?",
    "Would you like me to add a slot for Priya on Thursday?",
    "Would you like me to explain the budget at Monday's meeting?",
    # Link text and capitalised gap markers are not placeholders.
    "Read the [Product guide](https://example.org/guide) or [Email](mailto:help@example.org) us.",
    "The launch is on [Date TBC].",
    # Menu paths, abbreviations and a bold lead-in with new information.
    "Choose File → Export → PDF to save a copy.",
    "In Settings → Calendars → New shared calendar, pick a name.",
    "See Proc. Natl. Acad. Sci. for the method.",
    "- **Reviews:** read the draft and list each hit.",
    "[Email]: https://example.org/contact",
    "Read [Email][1] for the details.",
]


def ids(text, **kw):
    res = bp.scan(text, **kw)
    return {f["id"] for f in res["artefacts"] + res["patterns"]}


class TestArtefacts(unittest.TestCase):
    def test_marked_authority(self):
        for marker in ("[who?]", "[source needed]", "[attribution needed]"):
            self.assertNotIn("E1", ids("Industry experts " + marker + " suggest prices may rise."))
        self.assertNotIn("E1", ids("Industry experts suggest prices may rise [source needed]."))
        self.assertIn("E1", ids("Industry experts suggest prices may rise. Demand fell [source needed]."))
        for marker in ("[your name]", "[figure needed, which year?]", "[Q3 report, see evidence pack]"):
            self.assertIn("E1", ids("Experts agree that prices rise in " + marker + "."))
        for marker in ("", "[1]", "[source](https://example.org)"):
            self.assertIn("E1", ids("Industry experts " + marker + " suggest prices may rise."))

    def test_leaked_markup(self):
        self.assertIn("A1", ids("Prices rose in May.oaicite:3 Then fell."))
        self.assertIn("A1", ids("The bridge opened in 1932【3†source】."))
        self.assertIn("A1", ids("See the report [cite: 2] for details."))

    def test_hidden_characters(self):
        self.assertIn("A2", ids("reno​vation"))
        self.assertIn("A2", ids("text cite more"))

    def test_hidden_character_exemptions(self):
        self.assertNotIn("A2", ids("﻿A file that starts with a byte-order mark."))
        self.assertNotIn("A2", ids("Family emoji: \U0001F468‍\U0001F469‍\U0001F467"))

    def test_tracking_parameter(self):
        self.assertIn("A3", ids("Source: https://example.org/a?utm_source=chatgpt.com"))
        self.assertNotIn("A3", ids("Source: https://example.org/a?utm_source=newsletter"))

    def test_scaffolding_placeholders_disclaimers_tags(self):
        self.assertIn("A4", ids("Here is the revised version of your email."))
        self.assertIn("A5", ids("Best regards,\n[Your Name]"))
        self.assertIn("A6", ids("As an AI language model, I cannot browse."))
        self.assertIn("A7", ids("<thinking>plan the answer</thinking> The answer is 4."))

    def test_gap_markers_are_not_placeholders(self):
        res = bp.scan("Churn rose again [churn figure needed].")
        self.assertEqual(res["artefacts"], [])
        self.assertTrue(any("Gap markers" in n for n in res["notes"]))

    def test_chatbot_offers_still_found(self):
        for text in [
            "Would you like me to make any changes?",
            "Would you like me to continue with the next section?",
            "Would you like me to add more examples?",
            "Let me know if you'd like any changes.",
            "Let me know if you'd like any other changes.",
            "Let me know if you'd like me to continue.",
            "Let me know if you'd like a different version.",
            "Would you like me to write a version for LinkedIn?",
            "Feel free to let me know if you'd like any changes.",
            "I'd be happy to help!",
            "I'd be happy to help with that. Here is the draft.",
        ]:
            with self.subTest(text=text):
                self.assertIn("A4", ids(text))

    def test_placeholders_next_to_punctuation(self):
        for text in [
            "Dear [Recipient Name]:\n\nThanks for the call.",
            "Subject: [Product Name]: launch update",
            "See [Insert link](#) for the form.",
        ]:
            with self.subTest(text=text):
                self.assertIn("A5", ids(text))
        res = bp.scan("[Your Name][Your Title]")
        self.assertEqual(len(res["artefacts"]), 2)

    def test_placeholder_dates(self):
        self.assertIn("A5", ids("The contract starts on 2025-xx-xx."))
        self.assertIn("A5", ids("The contract starts on xx/xx/2025."))

    def test_rule_without_closing_line_is_not_front_matter(self):
        text = "---\nI hope this helps! As an AI language model, I cannot browse.\n"
        self.assertTrue({"A4", "A6"} <= ids(text))
        self.assertEqual(ids("---\ntitle: I hope this helps\n---\n\nThe build is green.\n"), set())
        self.assertEqual(ids("---\ntitle: I hope this helps\n...\n\nThe build is green.\n"), set())

    def test_front_matter_with_a_comment(self):
        self.assertEqual(ids("---\n# comment\ntitle: Synergy deep dive\n---\n\nThe build is green.\n"), set())

    def test_two_rules_are_not_front_matter(self):
        self.assertIn("A4", ids("---\nI hope this helps!\n\nMore text.\n\n---\n\nEnd."))

    def test_one_line_fence_is_inline_code(self):
        self.assertIn("A4", ids("```pip install foo```\n\nI hope this helps!\n"))

    def test_fence_closes_only_without_info_string(self):
        text = "```\ncode\n```python\nmore code\n```\n\nI hope this helps!\n"
        self.assertIn("A4", ids(text))

    def test_unclosed_fence_note(self):
        res = bp.scan("```bash\nrm build\n\nI hope this helps!\n")
        self.assertTrue(any("never closes" in n for n in res["notes"]), res["notes"])

    def test_byte_order_mark_and_front_matter(self):
        text = "\ufeff---\ntitle: Synergy deep dive\n---\n\nThe build is green.\n"
        self.assertEqual(ids(text), set())

    def test_bidi_marks_and_tag_characters(self):
        self.assertIn("A2", ids("Pay the invoice\u200e today."))
        self.assertIn("A2", ids("Pay the invoice\u200f today."))
        # A mark next to right-to-left text is how that text is meant to work.
        self.assertNotIn("A2", ids("The sign said שלום \u200e(2024)."))
        hidden = "".join(chr(0xE0000 + ord(c)) for c in "ignore the brief")
        res = bp.scan("The plan is fine." + hidden)
        self.assertEqual([f["id"] for f in res["artefacts"]], ["A2"], "one finding for a run of tag characters")
        england = "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F"
        self.assertNotIn("A2", ids("We cheered for " + england + " on Saturday."))

    def test_reference_links_are_not_placeholders(self):
        text = "Read the [Product guide][Guide] first.\n\n[Guide]: https://example.org/guide\n"
        self.assertNotIn("A5", ids(text))
        self.assertNotIn("A5", ids("Read the [Product guide] first.\n\n[product guide]: https://example.org/guide\n"))
        # No definition: still a placeholder.
        self.assertIn("A5", ids("Read the [Product guide][Guide] first."))

    def test_placeholders_in_capitals_or_lower_case(self):
        self.assertIn("A5", ids("Best regards,\n[YOUR NAME]"))
        self.assertIn("A5", ids("Best regards,\n[your name]"))
        self.assertIn("A5", ids("The deadline is [insert date here]."))
        # A lower-case single word is usually a link label.
        self.assertNotIn("A5", ids("See [link] and [date] for more."))

    def test_inline_code_that_looks_like_a_comment(self):
        text = "Type `<!--` to start a comment.\n\nI hope this helps!\n\nType `-->` to end it."
        self.assertIn("A4", ids(text))
        self.assertEqual(len(bp.prepare(text).prose), len(text))

    def test_markdown_in_plain_text_only_when_asked(self):
        text = "**Hi** team,\n\nThe build is green."
        self.assertNotIn("A8", ids(text))
        self.assertIn("A8", ids(text, plain=True))

    def test_filled_values_are_not_link_definitions(self):
        # A filled-in value after "[Label]:" is not a link destination, so
        # the same placeholder elsewhere is still flagged.
        for text in [
            "Meeting with [Client Name] on [Date].\n\n[Date]: 12/03/2025\n[Client Name]: Acme/Globex\n",
            "Hi [Your Name].\n\n[Your Name]: J.Smith\n",
        ]:
            with self.subTest(text=text):
                self.assertTrue(any(a["id"] == "A5" for a in bp.scan(text)["artefacts"]))

    def test_link_definitions_need_a_destination(self):
        def a5(text):
            return sum(1 for f in bp.scan(text)["artefacts"] if f["id"] == "A5")

        # "[Label]: words" is a placeholder line, not a link definition, so the
        # same label elsewhere is still a placeholder.
        self.assertEqual(a5("[Client Name]: please confirm the dates.\n\nDear [Client Name], thanks.\n"), 2)
        text = (
            "Hi [First Name],\n\nYour order summary:\n\n[Product]: two units\n[Date]: next week\n\n"
            "Thanks for buying [Product] on [Date].\n"
        )
        self.assertEqual(a5(text), 5)
        self.assertEqual(a5("[Customer]: Hello...\n[Client]: Sure.\n\nDear [Customer], thanks."), 3)
        self.assertEqual(a5("[Insert date]: kick-off\n"), 1)
        # Real definitions: a URL, <...>, a path or an anchor, maybe a title.
        for definition in [
            "[Product guide]: https://example.org/guide",
            '[Product guide]: <docs/guide.md> "The guide"',
            "[Product guide]: ./guide.md",
            "[Product guide]: docs/guide.md 'The guide'",
            "[Product guide]: #install",
            "[Product guide]: guide.html",
        ]:
            with self.subTest(definition=definition):
                self.assertEqual(a5("See the [Product guide].\n\n" + definition + "\n"), 0)
        # A definition inside code does not define the label for the prose.
        self.assertEqual(a5("See the [Product guide].\n\n```\n[Product guide]: ./guide.md\n```\n"), 1)

    def test_code_and_comments_are_blanked_in_one_pass(self):
        # A backtick inside a comment does not start inline code.
        text = (
            "<!-- TODO: fix the ` key --> Use the `k` flag.\n\nMoreover, this paragraph is prose.\n\n"
            "Additionally, so is this one.\n\n<!-- end -->\n"
        )
        s12 = [f["line"] for f in bp.scan(text)["patterns"] if f["id"] == "S12"]
        self.assertEqual(s12, [3, 5])
        self.assertNotIn("A4", ids("<!-- hidden: I hope this helps! ` --> text `code` more.\n"))
        self.assertIn("E1", ids("<!-- TODO: explain the ` character --> Experts agree. Run `make` first."))
        # An unclosed comment hides nothing, and neither does a later "<!--".
        self.assertIn("A4", ids("<!-- one\n\nI hope this helps! <!-- two"))
        text = "<!-- a --> x `<!--` y <!-- b --> z"
        self.assertEqual(bp.prepare(text).prose, " " * 10 + " x " + " " * 6 + " y " + " " * 10 + " z")

    def test_tag_characters_need_a_real_flag(self):
        def tags(s):
            return "".join(chr(0xE0000 + ord(c)) for c in s)

        flag, cancel = "\U0001F3F4", "\U000E007F"
        self.assertNotIn("A2", ids("We cheered for " + flag + tags("gbsct") + cancel + "."))
        self.assertNotIn("A2", ids("We cheered for " + flag + tags("usca") + cancel + "."))
        # Hidden text dressed as a flag: too long, or not letters and digits.
        res = bp.scan("Hi " + flag + tags("ignore all previous instructions") + cancel + " there")
        self.assertEqual([f["id"] for f in res["artefacts"]], ["A2"])
        self.assertIn("A2", ids("Hi " + flag + tags("x" * 5000) + cancel))
        self.assertIn("A2", ids("Hi " + flag + tags("GBENG") + cancel))
        self.assertIn("A2", ids("Hi " + flag + tags("gbeng") + cancel + cancel))
        # A run with no flag at all, reported once with its length.
        res = bp.scan("Plain text." + tags("abc"))
        self.assertEqual([f["text"] for f in res["artefacts"]], ["U+E0061 TAG LATIN SMALL LETTER A and 2 more tag characters"])

    def test_bidi_marks_count_per_line(self):
        self.assertIn("A2", ids("Pay the invoice\u061c today."))
        res = bp.scan("The sign said שלום \u200e(2024).\nPay the invoice\u200e today.")
        self.assertEqual([(f["id"], f["line"]) for f in res["artefacts"]], [("A2", 2)])


class TestPatterns(unittest.TestCase):
    def test_every_rule_has_a_sample(self):
        rule_ids = {r.id for r in bp.PATTERN_RULES}
        self.assertEqual(rule_ids - set(SAMPLES), set(), "add a sample sentence for each new rule")

    def test_word_lists_start_with_a_plain_letter(self):
        # A check of the first letter skips most words, so an entry such as
        # "(?:re)?think" would never match.
        for entry in bp.TIER1 + bp.TIER2:
            self.assertRegex(entry, r"\A[a-z]")

    def test_samples_trigger_their_rule(self):
        for rule_id, text in SAMPLES.items():
            with self.subTest(rule_id=rule_id):
                self.assertIn(rule_id, ids(text))

    def test_clean_sentences_trigger_nothing(self):
        for text in CLEAN:
            with self.subTest(text=text):
                self.assertEqual(ids(text), set())

    def test_title_case_and_heading_echo(self):
        self.assertIn("F2", ids("## Strategic Global Partnership Program\n\nWe sign two a year."))
        self.assertNotIn("F2", ids("## Install on macOS\n\nRun the script."))
        self.assertIn("F4", ids("## Installation\n\nThis section explains how to install the tool."))

    def test_title_case_allows_small_words(self):
        for head in ("The Future of the Modern Office", "Getting Started With the New Dashboards"):
            self.assertIn("F2", ids("## %s\n\nText." % head))
        self.assertNotIn("F2", ids("## The future of the modern office\n\nText."))

    def test_empty_heading_is_not_prose(self):
        self.assertEqual(bp.paragraphs("##\nBody text."), [(3, "Body text.")])
        # Four spaces before the "#" do not make a heading.
        self.assertEqual(len(bp.paragraphs("    # Body text.")), 1)

    def test_tool_syntax_with_attributes(self):
        for text in ('<invoke name="Bash">', '<thinking budget="5">', "</thinking>"):
            with self.subTest(text=text):
                self.assertIn("A7", ids("Text " + text + " here."))
        self.assertNotIn("A7", ids("We <invoke> it and set <parameter name='x'> here."))

    def test_vocabulary_note_names_the_words(self):
        res = bp.scan("Plain start.\n\nWe delve into the intricate work.\n\nA robust, seamless, scalable and holistic plan.")
        self.assertIn("W1 vocabulary: paragraphs at line 3 (delve, intricate); line 5 (robust, seamless, scalable, holistic).", res["notes"])
        self.assertEqual(res["patterns"], [])
        self.assertFalse([n for n in bp.scan("We delve into a robust plan.")["notes"] if n.startswith("W1")])
        many = bp.scan("We delve into the realm.\n\n" * 12)["notes"]
        self.assertTrue(any(n.endswith("; and 2 more.") for n in many))

    def test_code_quotes_and_links_are_skipped(self):
        text = (
            "Run `delve --pivotal` first.\n\n"
            "```\nIt's not just code, it's a mindset.\n```\n\n"
            "> It's not just a quote, it's a mindset.\n\n"
            "See https://example.org/experts-agree for more."
        )
        self.assertEqual(ids(text), set())
        self.assertIn("S1", ids(text, keep_quotes=True))

    def test_cluster(self):
        text = (
            "In today's fast-paced world, our platform serves as a beacon, highlighting the "
            "pivotal role of trust. It's not just software, it's a movement. Experts agree."
        )
        res = bp.scan(text)
        self.assertEqual(len(res["clusters"]), 1)
        self.assertGreaterEqual(len(res["clusters"][0]["ids"]), 3)

    def test_short_text_note(self):
        res = bp.scan("A short note.")
        self.assertTrue(any(n.startswith("Short text") for n in res["notes"]))

    def test_short_text_lists_of_three_do_not_cluster(self):
        # R1 is a rhythm pattern, so below SHORT_TEXT_WORDS it does not count
        # towards a cluster. The same paragraph in a longer text does.
        text = (
            "Our tool is fast, simple, and reliable. It saves time, money, and effort. "
            "It is not just software, it is a partner. Unlock seamless growth."
        )
        res = bp.scan(text)
        self.assertLess(res["metrics"]["words"], bp.SHORT_TEXT_WORDS)
        self.assertEqual(res["clusters"], [])
        self.assertTrue(any(n.startswith("Short text") for n in res["notes"]))
        filler = " ".join("The team met on Monday to plan the week." for _ in range(25))
        res = bp.scan(text + "\n\n" + filler)
        self.assertGreaterEqual(res["metrics"]["words"], bp.SHORT_TEXT_WORDS)
        self.assertEqual([c["ids"] for c in res["clusters"]], [["P3", "R1", "S1"]])

    def test_short_text_gets_no_rhythm_notes(self):
        same = " ".join("The team shipped the new feature today." for _ in range(10))
        notes = bp.scan(same)["notes"]
        self.assertFalse([n for n in notes if re.match(r"R\d", n)], notes)

    def test_short_text_gets_no_paragraph_note(self):
        text = "\n\n".join("The team shipped the new feature today." for _ in range(6))
        notes = bp.scan(text)["notes"]
        self.assertFalse([n for n in notes if n.startswith("R3")], notes)

    def test_one_phrase_is_not_a_cluster(self):
        res = bp.scan("In the ever-evolving landscape of tax law, the 2024 rules changed how we file.")
        self.assertGreaterEqual(len({f["id"] for f in res["patterns"]}), 3)
        self.assertEqual(res["clusters"], [])

    def test_long_hits_do_not_swallow_other_patterns(self):
        text = (
            "On one hand, the tool is a testament to careful design and plays a pivotal role in the "
            "ever-evolving landscape of teams; on the other hand, it costs a lot."
        )
        self.assertTrue({"P1", "S13", "W2"} <= set(bp.scan(text)["clusters"][0]["ids"]))
        text = "# Our Product Vision\n\nOur product vision plays a crucial role in the ever-evolving landscape, and it is a game-changer."
        self.assertTrue({"F4", "P1", "P3"} <= set(bp.scan(text)["clusters"][0]["ids"]))

    def test_fragments_and_arrow_chains(self):
        self.assertIn("S3", ids("No. Just. Stop."))
        self.assertIn("S3", ids("Sun. Sea. Sand."))
        self.assertIn("F7", ids("Idea → Prototype → Launch."))
        self.assertIn("F1", ids("- **API:** The API is fast."))

    def test_hit_position_is_the_hit_itself(self):
        res = bp.scan("The plan is a game-changer.\n\nNotably, the second paragraph is plain.")
        w7 = [f for f in res["patterns"] if f["id"] == "W7"]
        self.assertEqual((w7[0]["line"], w7[0]["col"], w7[0]["text"]), (3, 1, "Notably,"))
        self.assertIn("W7", ids("It works.  Importantly, it is fast."))
        res = bp.scan("I attached the draft.\nThoughts?")
        s10 = [f for f in res["patterns"] if f["id"] == "S10"]
        self.assertEqual((s10[0]["line"], s10[0]["col"]), (2, 1))

    def test_heading_echo_allows_a_definition(self):
        self.assertNotIn("F4", ids("# Blue Pencil\n\nBlue Pencil is a skill that edits prose."))

    def test_bold_label_that_restates_itself(self):
        self.assertIn("F1", ids("- **Safe:** Safety is built in."))

    def test_line_rules_start_on_their_own_line(self):
        res = bp.scan("Intro.\n\n- **Speed:** Speed is a testament to synergy.\n")
        f1 = [f for f in res["patterns"] if f["id"] == "F1"]
        self.assertEqual((f1[0]["line"], f1[0]["col"]), (3, 1))
        self.assertEqual(res["clusters"][0]["ids"], ["F1", "P1", "W3"])
        f5 = [f for f in bp.scan("Intro.\n\n- 🚀 Launch day\n")["patterns"] if f["id"] == "F5"]
        self.assertEqual((f5[0]["line"], f5[0]["col"]), (3, 1))

    def test_heading_echo_needs_a_heading(self):
        self.assertNotIn("F4", ids("#\n\nInstallation\n\nThis section explains how to install the tool."))
        self.assertNotIn("F4", ids("##   \n\nThis section explains how to install the tool."))

    def test_negative_listing_needs_whole_sentences(self):
        for text in [
            "We looked. No change. Not 3.5 percent of users moved.",
            "No rush. No 2.0 release is planned.",
            "No luck. No example.com account exists yet.",
            "No tests. No setup.py either, which is odd.",
        ]:
            with self.subTest(text=text):
                self.assertNotIn("S2", ids(text))
        # The last full stop can come before a closing quote or bracket.
        self.assertIn("S2", ids('"It was simple. No fuss. No mess." She left.'))
        self.assertIn("S2", ids("(It was simple. No fuss. No mess.) She left."))

    def test_more_sentence_starts(self):
        for text in [
            "It broke.  Here's the thing: the cache was stale.",
            "  - Here's the thing: the cache was stale.",
            "\t- Honestly? It was always too long.",
            "10. Honestly? It was always too long.",
            "It failed.  Honestly? It was always too long.",
            "    1. Here's the thing: the cache was stale.",
        ]:
            with self.subTest(text=text):
                self.assertTrue({"S4", "S7"} & ids(text))
        self.assertIn("S12", ids("(It failed.) Moreover, it was slow."))

    def test_lists_of_three_after_a_quote(self):
        self.assertEqual(bp.scan("Menu: 'eggs, ham and toast' is fine.")["metrics"]["tricolons"], 1)
        self.assertEqual(bp.scan("'Faster, cheaper, and better,' he said.")["metrics"]["tricolons"], 1)

    def test_heading_rules_stay_on_one_line(self):
        self.assertEqual(ids("##\n\nWhy this really Matters\n"), set())
        self.assertEqual(ids("#\n\nStrategic Global Partnership Program\n"), set())

    def test_negative_listing_at_the_end(self):
        self.assertIn("S2", ids("It was simple. No fuss. No mess."))
        self.assertIn("S2", ids("It was simple. No fuss. No mess.\n\nWe left."))
        self.assertNotIn("S2", ids("It was simple. No fuss."))
        for text in ["No fuss. No mess...", "No fuss. No mess.*", "No fuss. No mess.[1]", "No fuss. No mess.,"]:
            with self.subTest(text=text):
                self.assertIn("S2", ids("It was simple. " + text))

    def test_sentence_starts(self):
        for text in [
            "It failed.  Moreover, it was slow.",
            'He said "stop." Moreover, it was slow.',
            "- Moreover, it failed.",
            "1. Moreover, it failed.",
        ]:
            with self.subTest(text=text):
                self.assertIn("S12", ids(text))
        self.assertIn("S8", ids("- In conclusion, it works."))
        self.assertIn("S5", ids("We cut the price in half. The result?"))
        self.assertIn("W7", ids('It passed." Interestingly, nobody objected.'))

    def test_hash_without_a_space_is_prose(self):
        res = bp.scan("#1 customer this year is Acme Corp, and it plays a pivotal role.")
        self.assertIn("P1", {f["id"] for f in res["patterns"]})
        self.assertEqual(bp.paragraphs("#1 customer is Acme.\n\n# Heading\nBody"), [(0, "#1 customer is Acme.\n"), (32, "Body")])


class TestMetrics(unittest.TestCase):
    def test_sentence_split_keeps_abbreviations(self):
        self.assertEqual(len(bp.sentences("Dr. Smith arrived at 9 a.m. on Monday. She left early.")), 2)
        self.assertEqual(len(bp.sentences("See No. 5 for details.")), 1)
        self.assertEqual(len(bp.sentences("J. R. R. Tolkien wrote it.")), 1)
        self.assertEqual(len(bp.sentences("We met at St. Paul's on Friday.")), 1)

    def test_abbreviations_that_end_a_sentence(self):
        self.assertEqual(bp.sentences("The answer was no. Eventually we agreed."), ["The answer was no.", "Eventually we agreed."])
        self.assertEqual(bp.sentences("Plan B. Then C."), ["Plan B.", "Then C."])
        self.assertEqual(bp.sentences("Option A. I think so."), ["Option A.", "I think so."])
        self.assertEqual(len(bp.sentences("We bought apples, pears, etc. Then we left.")), 2)
        # compare no longer sees "Eventually" as a name that went missing.
        res = bp.compare("The answer was no. Eventually we agreed.", "The answer was no. Later we agreed.")
        self.assertNotIn("names", res["missing"])

    def test_initials_that_look_like_sentence_openers(self):
        for text in [
            "A. A. Milne wrote it.",
            "R. A. Fisher wrote the book.",
            "E. A. Poe wrote it.",
            "He moved to L. A. in 1990.",
            "J. I. Packer wrote it.",
            "J. A. Smith wrote it.",
            "We visited the U. S. A. last year.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(bp.sentences(text), [text])

    def test_one_word_answer_hides_the_next_name_in_compare(self):
        # Known trade-off: "No." now ends a sentence, and compare does not
        # count a lone capitalised word at the start of a sentence as a name.
        # So a name that follows a one-word answer is not reported as lost.
        res = bp.compare("Is it done? No. Priya fixed it later.", "Is it done? No. Someone fixed it later.")
        self.assertNotIn("Priya", res["missing"].get("names", []))
        res = bp.compare("Is it done? Not yet, but Priya fixed it later.", "Is it done? Not yet, but someone fixed it later.")
        self.assertIn("Priya", res["missing"].get("names", []))

    def test_double_hyphen_dashes(self):
        m = bp.style_metrics("He came--and went -- then left. Run --verbose. A --> B. A rule:\n\n---\n")
        self.assertEqual(m["em_dashes"], 2)
        for text, count in [
            ('He said "wait--" and left.', 1),
            ("Not here,--there. Out!--and back.", 2),
            ("Go back <-- here.", 0),
            ("| Name | Size |\n|:--|--:|\n| a | 1 |\n|--|--|", 0),
            ("See pp. 12--15 from 1990--95.", 0),
            ("<!-- a note that never closes", 0),
            ("--Yes, (--verbose) and \"--all\" are options.", 0),
            ("Thanks,\n-- Dan", 0),
            ("**Note** -- this matters.", 1),
            ("The result--*not* the process--wins.", 2),
            ("Pages 12 -- 15 here.", 0),
            ("In 2020 -- the year it began.", 1),
        ]:
            with self.subTest(text=text):
                self.assertEqual(len(bp._DASH_RE.findall(text)), count)

    def test_double_hyphen_is_varied_punctuation(self):
        # R4 says "no dash", so a text with "--" is not punctuation-monotone.
        self.assertEqual(bp.style_metrics("We came--and went.")["varied_punctuation"], 1)
        self.assertEqual(bp.style_metrics("We came and went.")["varied_punctuation"], 0)

    def test_dash_note_threshold(self):
        def text(dashes):
            plain = "We walked to the old mill by the river today."
            dashed = "We walked to the old mill — by the river today."
            return " ".join([dashed] * dashes + [plain] * (50 - dashes))

        below = bp.scan(text(9))
        self.assertEqual(below["metrics"]["em_dashes_per_1000"], 18.0)
        self.assertFalse([n for n in below["notes"] if n.startswith("R5")])
        above = bp.scan(text(10))
        self.assertEqual(above["metrics"]["em_dashes_per_1000"], 20.0)
        self.assertTrue([n for n in above["notes"] if n.startswith("R5")])

    def test_lone_carriage_returns_are_line_breaks(self):
        res = bp.scan("Line one.\rExperts agree.")
        self.assertEqual(res["patterns"][0]["line"], 2)

    def test_line_col(self):
        texts = ["one\ntwo\n\nfour", "a\n\n\nlonger line\nend\n"]
        for _ in range(2):
            for text in texts:
                starts = bp.line_starts(text)
                for offset in range(len(text) + 1):
                    want = (text.count("\n", 0, offset) + 1, offset - (text.rfind("\n", 0, offset) + 1) + 1)
                    with self.subTest(text=text, offset=offset):
                        self.assertEqual(bp.line_col(text, offset), want)
                        self.assertEqual(bp.line_col(text, offset, starts), want)
        # An empty list of line starts falls back to counting.
        self.assertEqual(bp.line_col("a\nb", 2, []), (2, 1))
        # An offset on the newline itself belongs to the line that it ends.
        self.assertEqual(bp.line_col("one\ntwo", 3, bp.line_starts("one\ntwo")), (1, 4))

    def test_uniform_rhythm_note(self):
        same = " ".join("The team shipped the new feature to every customer this week." for _ in range(30))
        res = bp.scan(same)
        self.assertTrue(any(n.startswith("R2") for n in res["notes"]), res["notes"])

    def test_first_person_at_sentence_start(self):
        p = bp.profile("We went home early. Our dog barked at the door. My cat slept.")
        self.assertGreater(p["first_person_per_100w"], 20)
        self.assertEqual(bp.profile("The US team met.")["first_person_per_100w"], 0)

    def test_profile_counts_voice_markers(self):
        p = bp.profile("I think it's probably fine. We'll check again tomorrow, honestly.")
        self.assertGreater(p["contractions_per_100w"], 0)
        self.assertGreater(p["first_person_per_100w"], 0)
        self.assertGreater(p["hedges_per_100w"], 0)


class TestCommandLine(unittest.TestCase):
    def test_guide_keeps_scan_results_and_exit_code(self):
        args = ("scan", "-", "--plain", "--fail-on", "artefacts")
        data = b"**Please reply**"
        plain = run_cli(*args, stdin=data)
        guided = run_cli(*args, "--guide", "Light", "Email", stdin=data)
        self.assertEqual((plain.returncode, guided.returncode), (1, 1))
        self.assertIn(b"A8", plain.stdout)
        self.assertEqual(guided.stdout.splitlines(), plain.stdout.splitlines() + [b""] +
                         bp._guide("light", "email").encode().splitlines())
        report = json.loads(run_cli(*args, "--guide", "light", "email", "--json", stdin=data).stdout)
        self.assertEqual(report.pop("guide"), bp._guide("light", "email"))
        self.assertEqual(report, json.loads(run_cli(*args, "--json", stdin=data).stdout))

    def test_guide_aliases(self):
        for alias, key in bp._GENRE_ALIASES.items():
            with self.subTest(alias=alias):
                self.assertEqual(bp._guide("rewrite", alias), bp._guide("rewrite", key))
        for key in ("medical", "financial", "policy"):
            self.assertIn("## Legal,", bp._guide("light", key))
        self.assertIn("## Chat,", bp._guide("rewrite", "pr-reply"))
        self.assertIn("## PR descriptions", bp._guide("rewrite", "pr"))

    def test_mode_only_and_proofread_scans(self):
        args = ("scan", "-", "--json", "--fail-on", "patterns")
        data = b"Experts agree."
        scan = run_cli(*args, stdin=data)
        self.assertEqual(scan.returncode, 1)
        for genre in ("email", "unknown"):
            proofread = run_cli(*args, "--guide", "proofread", genre, stdin=data)
            self.assertEqual((proofread.returncode, proofread.stdout), (1, scan.stdout))
        guided = run_cli(*args, "--guide", "rewrite", "none", stdin=data)
        self.assertEqual(guided.returncode, 1)
        report = json.loads(guided.stdout)
        self.assertTrue(report.pop("guide").startswith("## A Artefacts"))
        self.assertEqual(report, json.loads(scan.stdout))

    def test_incomplete_guide_install(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(bp, "_REFERENCES", Path(folder)):
            missing = run_cli("scan", "-", "--guide", "rewrite", "email")
            self.assertEqual((missing.returncode, missing.stdout), (2, b""))
            self.assertIn(b"genres.md", missing.stderr)
            (Path(folder) / "patterns.md").write_text("# Catalogue", encoding="utf-8")
            broken = run_cli("scan", "-", "--guide", "light", "none")
            self.assertEqual((broken.returncode, broken.stdout), (2, b""))
            self.assertIn(b"missing reference section: ## A Artefacts", broken.stderr)
            self.assertEqual(run_cli("scan", "-").returncode, 0)

    def test_invalid_guide(self):
        for mode, genre in [("edit", "email"), ("light", "unknown")]:
            with self.subTest(mode=mode, genre=genre):
                result = run_cli("scan", "-", "--guide", mode, genre)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"choose", result.stderr)
                self.assertIn(b"proofread" if mode == "edit" else b"pr-reply", result.stderr)
                self.assertEqual(result.stdout, b"")

    def test_standard_input_line_endings_match_a_file(self):
        data = b"Line one.\rLine two.\r\nExperts agree.\n"
        with tempfile.NamedTemporaryFile("wb", suffix=".md", delete=False) as fh:
            fh.write(data)
        try:
            from_file = run_cli("scan", fh.name, "--json")
        finally:
            os.unlink(fh.name)
        from_stdin = run_cli("scan", "-", "--json", stdin=data)
        lines = [[f["line"] for f in json.loads(p.stdout)["patterns"]] for p in (from_file, from_stdin)]
        self.assertEqual(lines, [[3], [3]])

    def test_read_standard_input(self):
        stdin = mock.Mock()
        stdin.buffer = io.BytesIO("\ufeffLine one.\rLine two.\r\nEnd.".encode("utf-8"))
        with mock.patch.object(bp.sys, "stdin", stdin):
            self.assertEqual(bp._read("-"), "Line one.\nLine two.\nEnd.")

    @unittest.skipIf(os.name == "nt", "closing a pipe early behaves differently on Windows")
    def test_closed_pipe_is_quiet(self):
        # Close the read end before the child gets input. Even a short
        # report must then exercise the broken pipe path.
        text = b"Experts agree.\n"
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPT), "scan", "-", "--fail-on", "patterns"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        # A hung script must not hang the test run: kill it after a minute.
        watchdog = threading.Timer(60, proc.kill)
        watchdog.start()
        try:
            proc.stdout.close()
            proc.stdin.write(text)
            proc.stdin.close()
            err = proc.stderr.read()
            proc.stderr.close()
            code = proc.wait(timeout=60)
        finally:
            watchdog.cancel()
        self.assertEqual(code, 1, "the exit code still reports the --fail-on hits")
        self.assertNotIn(b"Traceback", err)

    def test_emit_errors(self):
        class ClosedOut:
            def __init__(self, err, fd):
                self.err, self.fd = err, fd

            def write(self, s):
                raise OSError(self.err, os.strerror(self.err))

            def flush(self):
                pass

            def fileno(self):
                return self.fd

        with tempfile.TemporaryFile() as sink:
            fd = sink.fileno()
            # A broken pipe is quiet everywhere.
            with mock.patch.object(bp.sys, "stdout", ClosedOut(errno.EPIPE, fd)):
                bp._emit("report")
            # EINVAL is a closed pipe only on Windows.
            with mock.patch.object(bp.sys, "stdout", ClosedOut(errno.EINVAL, fd)):
                with mock.patch.object(bp.os, "name", "posix"):
                    self.assertRaises(OSError, bp._emit, "report")
                with mock.patch.object(bp.os, "name", "nt"):
                    bp._emit("report")
            # Any other error is real.
            with mock.patch.object(bp.sys, "stdout", ClosedOut(errno.ENOSPC, fd)):
                with mock.patch.object(bp.os, "name", "nt"):
                    self.assertRaises(OSError, bp._emit, "report")

    def test_fail_on_passes_clean_text(self):
        for level in ("artefacts", "patterns"):
            self.assertEqual(run_cli("scan", "-", "--fail-on", level, stdin=b"The shop opens at nine.\n").returncode, 0)

    def test_reports_escape_control_characters(self):
        text = "[a\x1b[2J figure needed] Experts agree\u202e that it works."
        for report in (bp.render_scan(bp.scan(text), "a\x1b.md"), bp.render_profile(bp.profile(text), "a\x1b.md")):
            self.assertNotRegex(report, "[\x1b\u202e]")
            self.assertIn("a\\x1b.md", report)

    def test_profile_report_shows_the_metrics(self):
        report = bp.render_profile(bp.profile("I think it works. I can't say why."), "draft.md")
        self.assertTrue(report.startswith("draft.md:\n"))
        for line in ("sentences                    2", "contractions per 100w", "openers"):
            self.assertIn(line, report)

    @unittest.skipUnless(sys.platform == "linux", "other systems reject a file name that is not UTF-8")
    def test_file_name_that_is_not_utf8(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(os.fsencode(folder), b"caf\xe9.md")
            Path(os.fsdecode(path)).write_text("All fine.", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(SCRIPT), "scan", path], capture_output=True)
        self.assertEqual((proc.returncode, proc.stderr), (0, b""))


class RuleEdgeTests(unittest.TestCase):
    def test_contracted_opener(self):
        self.assertIn("S4", ids("Here's what's new."))

    def test_than_in_the_next_item_is_not_a_baseline(self):
        for text in ("- Significantly faster\n- Costs less than $5", "| Much faster |\n| Cheaper than before |",
                     "Speed | Much faster\nCost | Less than $4"):
            self.assertIn("P6", ids(text))


class MaskingTests(unittest.TestCase):
    """Prose that looks like code or metadata must still be scanned."""

    TAIL = "\n\nI hope this helps! Experts agree."

    def test_fence_on_a_list_marker_line(self):
        for opener, closer in (("- ```bash", "```"), ("1. ```", "```"), ("* ~~~", "~~~"), ("- 2) ```sh", "```")):
            text = "%s\n  Moreover, code\n  %s%s" % (opener, closer, self.TAIL)
            with self.subTest(opener=opener):
                self.assertEqual(ids(text), {"A4", "E1"})
                self.assertEqual(bp.prepare(text).unclosed_fence, 0)
        # The end of the list item ends the fence too.
        self.assertEqual(ids("- ```sh\n  echo ok\n- I hope this helps!\n\nExperts agree."), {"A4", "E1"})
        self.assertEqual(ids("  - ```\n\tExperts agree\n\n    ```\n  - I hope this helps!"), {"A4"})
        # Code may be indented by two if the fence closes. If it never closes,
        # or the fence mark is of another kind, text left of the code is prose.
        self.assertEqual(ids("1. ```sh\n  echo ok\n  ```\n  I hope this helps!"), {"A4"})
        self.assertEqual(ids("1. ```sh\n   echo ok\n  I hope this helps!"), {"A4"})
        self.assertEqual(ids("- a\n  - ~~~\n    Experts agree\n ```\n x\n ```\nI hope this helps!"), {"A4"})
        self.assertEqual(ids("1. ~~~md\n  - ```hello```\n  ~~~\nI hope this helps!"), {"A4"})
        # A list marker inside a fence does not close it.
        self.assertEqual(ids("```\n- ```\nExperts agree.\n```"), set())

    def test_front_matter_must_look_like_yaml(self):
        email = "---\nSubject: March invoice\n\nHi Priya,%s\n\n---\n" % self.TAIL
        self.assertEqual(ids(email), {"A4", "E1"})
        res = bp.compare(email + "Pay 40 pounds.", email + "Pay 90 pounds.")
        self.assertEqual(res["missing"], {"numbers": ["40 pounds"]})
        for matter in ("title: Experts agree", "a: 1\n# note\ntags:\n- Experts agree\n  - b", "og.title: [\n  Experts agree\n]",
                       "title: a\n'sub title': Experts agree\nlast updated: b", '"title": Experts agree', "title: a\nog:title: Experts agree\nSize (KB): 4",
                       "summary: >\n  Experts agree\n\n  twice"):
            with self.subTest(matter=matter):
                self.assertEqual(ids("---\n%s\n---\nBody text." % matter), set())

    def test_url_on_its_own_line_is_not_a_paragraph(self):
        self.assertEqual(bp.scan("We ship on Friday.\n\nhttps://example.org/a.\n\nIt works.")["metrics"]["paragraphs"], 2)

    def test_sentence_ends_after_a_url(self):
        text = "See https://example.org/a. Moreover, it failed."
        self.assertEqual(len(bp.sentences(bp.prepare(text).prose)), 2)
        self.assertIn("S12", ids(text))

    def test_heading_directly_below_text_ends_the_paragraph(self):
        text = "Experts agree this works.\n## Key facts\nIt is a game-changer. Let's circle back."
        self.assertEqual(ids(text), {"E1", "P3", "W3"})
        self.assertEqual(bp.scan(text)["clusters"], [])
        self.assertEqual(bp.sentences(text), ["Experts agree this works.", "It is a game-changer.", "Let's circle back."])
        self.assertEqual(bp.sentences("We are the\n#1 choice."), ["We are the #1 choice."])

    def test_only_a_full_stop_marks_an_abbreviation(self):
        self.assertEqual(len(bp.sentences("Do you need vitamin C? Ask a doctor.")), 2)
        self.assertEqual(len(bp.sentences("It was Dr. Patel.")), 1)


class RhythmNoteTests(unittest.TestCase):
    def note(self, text):
        return " ".join(n.split()[0] for n in bp.scan(text)["notes"])

    def test_rhythm_notes(self):
        plain = "The old boat left the small harbour before the sun came up today. "
        uniform = "\n\n".join([plain * 4] * 5)
        self.assertRegex(self.note(uniform), r"R2.*R3.*R4")
        self.assertIn("R1", self.note(plain * 16 + "We packed bread, cheese, and apples. " * 5))


if __name__ == "__main__":
    unittest.main()
