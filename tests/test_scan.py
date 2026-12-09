import re
import unittest

import _paths  # noqa: F401
import bluepencil as bp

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

    def test_markdown_in_plain_text_only_when_asked(self):
        text = "**Hi** team,\n\nThe build is green."
        self.assertNotIn("A8", ids(text))
        self.assertIn("A8", ids(text, plain=True))


class TestPatterns(unittest.TestCase):
    def test_every_rule_has_a_sample(self):
        rule_ids = {r.id for r in bp.PATTERN_RULES}
        self.assertEqual(rule_ids - set(SAMPLES), set(), "add a sample sentence for each new rule")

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


class TestMetrics(unittest.TestCase):
    def test_sentence_split_keeps_abbreviations(self):
        self.assertEqual(len(bp.sentences("Dr. Smith arrived at 9 a.m. on Monday. She left early.")), 2)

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


if __name__ == "__main__":
    unittest.main()
