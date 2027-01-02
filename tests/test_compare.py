import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import _paths  # noqa: F401
from _support import run_cli, sample_size
import bluepencil as bp

SCRIPT = _paths.SKILL / "scripts" / "bluepencil.py"

SOURCE = (
    "From Tuesday 4 March, the Team plan includes 20 shared calendars. "
    "Changes sync in under 5 seconds. Open Settings and click New calendar. "
    "Data refreshes every seven days."
)


def negations(old, new):
    return bp.compare(old, new)["negation_warnings"]


class TestCompare(unittest.TestCase):
    def test_compare_with_scan_matches_standalone_results(self):
        rewrite = SOURCE + " It's crucial to delve into the details. Thanks, Alex."
        brief = "Sign it from Alex."
        comparison, scan = bp.compare_with_scan(SOURCE, rewrite, brief)
        self.assertEqual(scan, bp.scan(rewrite))
        self.assertEqual(comparison, bp.compare(SOURCE, rewrite, brief))
        self.assertEqual(comparison["words"], {"before": 28, "after": 37, "ratio": 1.32})
        drift = {d["metric"]: d for d in comparison["drift"]}
        self.assertEqual(drift["contractions_per_100w"]["after"], 2.7)
        self.assertNotIn("names", comparison["added"])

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

    def test_table_cell_openers(self):
        table = "| Starting point | First record | Neither may exist |\n| Effect on file | Append to it |"
        self.assertNotIn("names", bp.compare("", table)["added"])
        named = "| Sent by Sarah | Priya | CSV only |"
        self.assertEqual(bp.compare("", named)["added"]["names"], ["CSV", "Priya", "Sarah"])
        self.assertEqual(bp.compare("", "| Owner | Sarah approved |")["added"]["names"], ["Sarah"])
        self.assertChange("| Export | Priya reviews it |", "| Export | Marcus reviews it |",
                          "names", ["Priya"], ["Marcus"])
        self.assertIn("Dropbox", bp.compare("", "| Dropbox sync and 5 GB |")["added"]["names"])

    def test_table_labels_and_descriptions_are_not_names(self):
        for row in ("| Fresh export | Creates both files |", "| Resumed export | Writes the file |"):
            self.assertNotIn("names", bp.compare("", row)["added"])
        self.assertEqual(bp.compare("", "| Owner | Marcus approved |")["added"]["names"], ["Marcus"])

    def test_nested_step_numbers(self):
        nested = "1. A\n   1. a\n   2. b\n2. B"
        bullets = "1. A\n   - a\n   - b\n2. B"
        for source, edited in ((nested, bullets), (bullets, nested)):
            result = bp.compare(source, edited)
            self.assertNotIn("numbers", result["added"])
            self.assertNotIn("numbers", result["missing"])
        separate = "1. A\n   1. a\n2. B\n   2. b"
        self.assertEqual(bp.compare("", separate)["added"]["numbers"], ["1", "2"])

    def test_step_numbers(self):
        steps = "1. Write 100 records.\n2. Save the cursor."
        self.assertEqual(bp.compare("", steps)["added"]["numbers"], ["100"])
        for gap in ("\n\n", "\n   in order.\n", "\n   - Check the ID.\n", "\n\n    ```sh\n    echo ok\n    ```\n\n"):
            with self.subTest(gap=gap):
                loose = steps.replace("\n", gap)
                for source, edited in ((steps, loose), (loose, steps)):
                    result = bp.compare(source, edited)
                    self.assertNotIn("numbers", result["added"])
                    self.assertNotIn("numbers", result["missing"])
        self.assertNotIn("numbers", bp.compare("", "1) `test`\n2) `check`")["added"])
        self.assertChange("401. Denied.\n403. Forbidden.", "401. Denied.\n404. Missing.",
                          "numbers", ["403"], ["404"])
        self.assertChange("14. Notify us.\n15. Pay.", "14. Notify us.\n16. Pay.", "numbers", ["15"], ["16"])
        self.assertChange(steps, steps.replace("100", "2"), "numbers", ["100"], ["2"])
        self.assertIn("42", bp.compare("", "42. That's the total.")["added"]["numbers"])
        self.assertIn("2026", bp.compare("", "2026. We moved.")["added"]["numbers"])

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

    def assertChange(self, old, new, kind, gone, came, context=""):
        """Only kind changed: every other kind of fact is the same."""
        res = bp.compare(old, new, context)
        want = ({kind: gone} if gone else {}, {kind: came} if came else {})
        self.assertEqual((res["missing"], res["added"]), want)

    def assertSame(self, old, new, context=""):
        res = bp.compare(old, new, context)
        self.assertEqual((res["missing"], res["added"]), ({}, {}))

    def test_changed_month_with_no_day(self):
        self.assertChange("It launches in March 2025.", "It launches in April 2025.", "dates", ["March 2025"], ["April 2025"])
        self.assertChange("It ships in March.", "It ships in June.", "dates", ["March"], ["June"])
        for old, new in [("May I ask a question?", "Can I ask a question?"), ("We may ship in May.", "We ship in May."),
                         ("In March, sales rose.", "Sales rose in March.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        # More detail is new, and less detail is lost.
        self.assertChange("It ships in March.", "It ships on 4 March.", "dates", None, ["4 March"])
        self.assertChange("It ships on 4 March 2025.", "It ships on 4 March.", "dates", ["4 March 2025"], None)

    def test_date_written_another_way(self):
        for old, new in [("It ships on 4 March.", "It ships on March 4."),
                         ("It ships March 4, 2026.", "It ships March 4 2026."),
                         ("It ships 4 March 2026.", "It ships March 4, 2026."),
                         ("It ships on 2025-03-04.", "It ships on 4 March 2025."),
                         ("On Tuesday we met.", "On tuesday we met.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        self.assertChange("Q1 2025 was good.", "Q1 was good.", "dates", ["Q1 2025"], None)

    def test_month_is_not_part_of_a_name(self):
        self.assertSame("In March Acme Corp launched a beta.", "Acme Corp launched a beta in March.")
        res = bp.compare("On Tuesday Acme Corp signed.", "On Tuesday Globex signed.")
        self.assertEqual(res["missing"]["names"], ["Acme Corp"])

    def test_names_in_headings(self):
        self.assertChange("# Report for Acme\n\nSales rose.", "# Report for Globex\n\nSales rose.", "names", ["Acme"], ["Globex"])
        # In a title-case heading every word is capitalised, so a reworded
        # heading loses no names.
        self.assertSame("# Why Our Platform Matters\n\nIt works.", "# What the platform does\n\nIt works.")

    def test_links_without_trailing_punctuation(self):
        for old, new in [("Read https://example.org/docs.", "Read https://example.org/docs before you start."),
                         ("Read **https://example.org/docs**, then go.", "Read https://example.org/docs first."),
                         ("(see https://example.org/a).", "See https://example.org/a."),
                         ("[docs](https://example.org/docs).", "Read the docs: https://example.org/docs"),
                         ("See https://en.wikipedia.org/wiki/Foo_(bar).", "See https://en.wikipedia.org/wiki/Foo_(bar) now.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        self.assertChange("Read https://example.org/docs.", "Read https://example.org/docs2.", "links",
                          ["https://example.org/docs"], ["https://example.org/docs2"])

    def test_relative_links_and_addresses(self):
        for old, new, a, b in [
            ("See [it](./docs/a.md).", "See [it](./docs/b.md).", "./docs/a.md", "./docs/b.md"),
            ("![x](img/a.png)", "![x](img/b.png)", "img/a.png", "img/b.png"),
            ('See [it](<a b.md> "T").', 'See [it](<a c.md> "T").', "a b.md", "a c.md"),
            ("See [it][1].\n\n[1]: ./a.md", "See [it][1].\n\n[1]: ./b.md", "./a.md", "./b.md"),
            ("Email jane@acme.com now.", "Email john@acme.com now.", "jane@acme.com", "john@acme.com"),
            ("Visit www.acme.com.", "Visit www.other.com.", "www.acme.com", "www.other.com"),
        ]:
            with self.subTest(old=old):
                self.assertChange(old, new, "links", [a], [b])
        self.assertChange("Ask josé@exämple.de.", "Ask jose@example.de.", "links", ["josé@exämple.de"], ["jose@example.de"])
        self.assertChange("See https://a.org/A.", "See https://a.org/a.", "links", ["https://a.org/A"], ["https://a.org/a"])
        self.assertChange("See [it](./a.md).", "See it.", "links", ["./a.md"], None)
        for old, new in [
            ("Visit www.acme.com.", "Visit https://www.acme.com now."),
            ("Visit https://www.acme.com.", "Visit www.acme.com now."),
            ("Email Jane@Acme.com.", "[Email us](mailto:jane@acme.com)."),
            ("He wrote [sic](as written) there.", "He wrote it there."),
            ("Email _jane@acme.com_ now.", "Email jane@acme.com now."),
            ("See _www.acme.com_ now.", "See www.Acme.com now."),
            ("See https://www.Acme.com/A now.", "See www.acme.com/A now."),
            ("[Us](A@B.com) here.", "[Us](a@b.com) here."),
            ("See [it](./guide.md).", "See [it](guide.md)."),
        ]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        self.assertSame("See [it](https://x.org/a_(b)).", "See https://x.org/a_(b) now.")
        self.assertEqual(bp._links("Use react@18.2.0 and icon@2x.png."), set())

    def test_currency_words(self):
        for old, new in [("It costs $50.", "It costs 50 euros."), ("It costs 50 dollars.", "It costs 50 euros."),
                         ("It costs fifty dollars.", "It costs fifty pounds."), ("A 5-dollar fee.", "A £5 fee."),
                         ("It costs one dollar.", "It costs one euro."),
                         ("We raised 5 million dollars.", "We raised €5m.")]:
            with self.subTest(old=old):
                self.assertIn("numbers", bp.compare(old, new)["missing"])
                self.assertIn("numbers", bp.compare(old, new)["added"])
        for old, new in [("It costs 5 US dollars.", "It costs $5."), ("We raised 5 million euros.", "We raised €5m."),
                         ("Use 5 pounds of flour.", "Use 5 lb of flour."), ("It costs ten euros.", "It costs €10."),
                         ("Add one pound of butter.", "Add a pound of butter.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)

        self.assertChange("It costs one dollar.", "It costs a euro.", "numbers", ["one dollar"], None)
        self.assertChange("It costs one dollar.", "It is free.", "numbers", ["one dollar"], None)
        self.assertSame("Add a pound of butter.", "Add one pound of butter.")

    def test_ordinal_of_month_and_lower_case_weekday(self):
        self.assertSame("Due on the 5th of March.", "Due on 5 March.")
        self.assertChange("Due on the 5th of March.", "Due on 6 March.", "dates", ["5th of March"], ["6 March"])
        self.assertChange("it ships on tuesday.", "it ships on friday.", "dates", ["tuesday"], ["friday"])
        self.assertChange("we meet on tuesdays.", "we meet on fridays.", "dates", ["tuesdays"], ["fridays"])
        self.assertSame("it ships on tuesday.", "It ships on Tuesday.")

    def test_units_are_part_of_the_number(self):
        for old, new in [("It has 100GB.", "It has 100TB."), ("It takes 5ms.", "It takes 5s."),
                         ("It takes 5 ms.", "It takes 5 s."), ("It took 2 hours.", "It took 2 days.")]:
            with self.subTest(old=old):
                res = bp.compare(old, new)
                self.assertIn("numbers", res["missing"])
                self.assertIn("numbers", res["added"])
        for old, new in [("It took 2 hours.", "It took two hours."), ("It took 2 hours.", "It took 2 hrs."),
                         ("Wait 30s.", "Wait 30 seconds."), ("Memory is 16gb.", "Memory is 16 GB."),
                         ("A 7-day trial.", "A seven-day trial."), ("It took 2 hours.", "It took 2.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)

    def test_version_numbers_keep_their_digits(self):
        self.assertChange("We need Python 3.1 here.", "We need Python 3.10 here.", "numbers", ["3.1"], ["3.10"])
        self.assertChange("Upgrade to version 2.5.", "Upgrade to version 2.50.", "numbers", ["2.5"], ["2.50"])
        self.assertSame("It took 2.5 seconds.", "It took 2.50 seconds.")
        res = bp.compare("Install v3.1 first.", "Install v3.10 first.")
        self.assertEqual(res["missing"]["versions"], ["v3.1"])

    def test_more_number_words(self):
        self.assertChange("Sixty users joined.", "Seventy users joined.", "numbers", ["Sixty"], ["Seventy"])
        self.assertChange("Refunds take fourteen days.", "Refunds take days.", "numbers", ["fourteen days"], None)
        for old, new in [("We have twenty-five seats.", "We have 25 seats."),
                         ("Two hundred and fifty people came.", "250 people came."),
                         ("Two dozen came.", "24 came."), ("One million users.", "1 million users."),
                         ("1 user.", "One user."), ("Ten percent agreed.", "10% agreed."),
                         ("Pick five six times.", "Pick 5 6 times.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        # "one" alone is too often not a number to count as a fact.
        self.assertSame("It is one of the best. No one minds.", "It is among the best.")

    def test_quotes_pair_in_order_and_may_wrap(self):
        self.assertSame('She said "no" and then "yes" loudly.', 'She said "no", then "yes", loudly.')
        self.assertSame('He said "this is a long quote that\nwraps" there.', 'He said "this is a long quote that wraps" there.')
        res = bp.compare('He said "ship it on time" today.', 'He said "ship it soon" today.')
        self.assertEqual(res["missing"]["quotes"], ["ship it on time"])

    def test_block_quote_and_task_list_open_a_sentence(self):
        self.assertSame("> Eventually we shipped it.", "> We shipped it.")
        self.assertSame("- [ ] Eventually we shipped it.", "- [ ] We shipped it.")

    def test_unicode_forms_and_scripts(self):
        import unicodedata

        self.assertSame("The grant went to " + unicodedata.normalize("NFC", "José") + ".",
                        "The grant went to " + unicodedata.normalize("NFD", "José") + ".")
        res = bp.compare("The grant went to Иван Петров.", "The grant went to Мария Иванова.")
        self.assertEqual((res["missing"]["names"], res["added"]["names"]), (["Иван Петров"], ["Мария Иванова"]))

    def test_context_outside_an_open_fence(self):
        old = "Run:\n\n```\nmake\n"
        new = "Run:\n\n```\nmake\n```\n\nIt takes 45 minutes."
        self.assertNotIn("numbers", bp.compare(old, new, "It takes 45 minutes.")["added"])
        self.assertIn("numbers", bp.compare(old, new)["added"])

    def test_number_misreads(self):
        self.assertChange("Rates rose .5%.", "Rates rose .9%.", "numbers", [".5%"], [".9%"])
        self.assertChange("It cost US$5 million.", "It cost A$5 million.", "numbers", ["US$5 million"], ["A$5 million"])
        for old, new in [("Expect 5 -10 days.", "Expect 5-10 days."), ("Rates of 0.5%.", "Rates of .5%."),
                         ("Meet at 9:30am.", "Meet at 9:30 a.m."), ("Meet at 10:00.", "Meet at 10am."),
                         ("Meet at 10 am.", "Meet at 10am."), ("Meet at 22:00.", "Meet at 10pm."),
                         ("If 10 does not work, say so.", "If 10:00 does not work, say so.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        self.assertChange("Meet at 9:30am.", "Meet at 9:45am.", "numbers", ["9:30am"], ["9:45am"])
        self.assertChange("Meet at 10:00.", "Meet at 10pm.", "numbers", ["10:00"], ["10pm"])

    def test_title_case_headings_name_nothing(self):
        # A heading capitalises its first words, or all of them, so a
        # reworded heading loses and adds no names.
        for old, new in [("## The Problem", "## What is wrong"), ("## Next Steps", "## What happens next"),
                         ("# Getting Started", "# Setup"), ("## Before You Begin", "## Prerequisites"),
                         ("## The Big Picture", "## Overview"), ("## What We Found", "## Findings"),
                         ("# Our Big Plan", "# The plan"),
                         ("## Intro", "## Release Notes\n\nX.\n\n## How It Works\n\nY.\n\n## Quick Start\n\nZ."
                                      "\n\n## Common Problems")]:
            with self.subTest(old=old):
                self.assertSame(old + "\n\nIt works.", new + "\n\nIt works.")

    def test_acronyms_and_later_names_in_headings(self):
        self.assertChange("# Why AWS Really Matters\n\nX.", "# Why GCP Really Matters\n\nX.", "names", ["AWS"], ["GCP"])
        self.assertChange("# Why AWS Matters\n\nX.", "# Why it matters\n\nX.", "names", ["AWS"], None)
        self.assertChange("## 5 GB plan\n\nX.", "## The plan\n\nX.", "numbers", ["5 GB"], None)

    def test_minus_sign_after_a_number(self):
        for old, new, gone, came in [("Revenue Q4 -3%.", "Revenue Q4 3%.", ["-3%"], ["3%"]),
                                     ("Growth 2024 -5%.", "Growth 2024 5%.", ["-5%"], ["5%"]),
                                     ("Change: 3% -2% net.", "Change: 3% 2% net.", ["-2%"], ["2%"]),
                                     ("Scores: 2024 -5, 2025 -7.", "Scores: 2024 5, 2025 7.", ["-5,", "-7"], ["5,", "7"])]:
            with self.subTest(old=old):
                self.assertChange(old, new, "numbers", gone, came)
        # A smaller number first, in the same unit, makes a range.
        self.assertSame("It costs $5 -$10.", "It costs $5-$10.")

    def test_stray_mark_does_not_steal_a_quote(self):
        self.assertChange('A 12" screen.\nShe said "it is fine" there.', 'A 12" screen.\nShe said "it is bad" there.',
                          "quotes", ["it is fine"], ["it is bad"])
        self.assertChange('- A 27" monitor\n- He said "ship it now" today', '- A 27" monitor\n- He said "ship it later" today',
                          "quotes", ["ship it now"], ["ship it later"])
        self.assertSame('He said "this is a long quote that\nwraps". Then he left.',
                        'He said "this is a long quote that wraps". Then he left.')
        self.assertSame('> She said "wait\n> for it" then.', '> She said "wait for it" then.')

    def test_quote_with_code_or_link_matches_itself(self):
        for text in ('He said "run `make` now" today.', 'He said "see https://example.org now" today.'):
            with self.subTest(text=text):
                self.assertSame(text, text)
        res = bp.compare('He said "run `make` now" today.', 'He said "run `make test` now" today.')
        self.assertEqual((res["missing"]["quotes"], res["added"]["quotes"]), (["run `make` now"], ["run `make test` now"]))

    def test_month_word_in_a_name(self):
        self.assertChange("We met Jan Smith.", "We met Jane Smith.", "names", ["Jan Smith"], ["Jane Smith"])
        self.assertChange("Ask Jan.", "Ask Petr.", "names", ["Jan"], ["Petr"])
        self.assertChange("Email Jan Kowalski today.", "Email Kowalski today.", "names", ["Jan Kowalski"], None)
        self.assertChange("Ask June about it.", "Ask her about it.", "names", ["June"], None)
        self.assertChange("We spoke to Brian May about it.", "We spoke to Brian about it.", "names", ["Brian May"], None)
        self.assertChange("Ask April Jones.", "Ask June Jones.", "names", ["April Jones"], ["June Jones"])
        self.assertSame("March forward with us.", "Go forward with us.")

    def test_month_in_a_date_context(self):
        self.assertChange("We met in May and June.", "We met in June.", "dates", ["May"], None)
        self.assertChange("The deadline is mid-March.", "The deadline is mid-April.", "dates", ["March"], ["April"])
        self.assertChange("- May: launch\n- June: test", "- June: test", "dates", ["May"], None)
        self.assertChange("Sales. May was strong.", "Sales. June was strong.", "dates", ["May"], ["June"])
        self.assertChange("It ships in March. Teams march on.", "It ships soon. Teams march on.", "dates", ["March"], None)

    def test_context_front_matter_counts(self):
        brief = "---\ntitle: Launch\nprice: $49\n---\n\nNotes for the email."
        self.assertSame("Notes.", "Notes. It costs $49.", context=brief)

    def test_capitalised_word_before_a_decimal_is_not_a_version(self):
        for old, new in [("Rated 4.0 stars.", "Rated 4 stars."), ("Approximately 2.50 points.", "Approximately 2.5 points."),
                         ("You need a GPA 3.50 or higher.", "You need a GPA 3.5 or higher."),
                         ("EPS 2.50 this year.", "EPS 2.5 this year."), ("Acme 2.50 per share.", "Acme 2.5 per share."),
                         ("Revenue in Germany 2.5 points.", "Revenue in Germany 2.50 points."),
                         ("We have 2.5 and 2.50 here.", "Acme 2.50 too.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        self.assertChange("Install Python 3.1 today.", "Install Python (3.10) today.", "numbers", ["3.1"], ["3.10"])
        self.assertChange("Python 3.10 is out.", "Python 3.1 is out.", "numbers", ["3.10"], ["3.1"])

    def test_v_prefix_is_the_same_version(self):
        self.assertSame("Install 3.10.2 first.", "Install v3.10.2 first.")
        self.assertChange("Install 3.10.2 first.", "Install v3.10.3 first.", "versions", ["3.10.2"], ["v3.10.3"])

    def test_one_with_a_unit_is_a_fact(self):
        self.assertChange("The warranty lasts one year.", "The warranty lasts one month.", "numbers",
                          ["one year"], ["one month"])
        self.assertChange("Refunds take one week.", "Refunds take a while.", "numbers", ["one week"], None)
        self.assertSame("One day, we shipped it.", "Eventually we shipped it.")

    def test_day_of_a_date_is_not_a_plain_number(self):
        self.assertChange("We had 12 staff on 12 May.", "We had staff on 12 May.", "numbers", ["12"], None)
        self.assertChange("Launch on 4 March.", "Launch on 4 March with 4 engineers.", "numbers", None, ["4"])
        # A year is the same number in a date or out of one.
        self.assertChange("In 2025 we grew.", "We grew in March 2025.", "dates", None, ["March 2025"])

    def test_bits_and_bytes(self):
        for old, new in [("It has 100Mbps.", "It has 100MBps."), ("It has 100Gb.", "It has 100GB."),
                         ("It has 100Mbps.", "It has 100Gbps.")]:
            with self.subTest(old=old):
                self.assertChange(old, new, "numbers", [old[7:-1]], [new[7:-1]])

    def test_time_without_am_or_pm_may_be_two_numbers(self):
        self.assertSame("The score was 2:15.", "The score was 2 to 15.")
        self.assertSame("Read John 3:16 now.", "Read John 3, verse 16 now.")
        self.assertChange("Meet at 9:30.", "Meet at 9:45.", "numbers", ["9:30"], ["9:45"])

    def test_hyphenated_units(self):
        self.assertChange("A 7-day trial.", "A 7-week trial.", "numbers", ["7-day"], ["7-week"])
        self.assertChange("A 30-day trial.", "A 30-minute trial.", "numbers", ["30-day"], ["30-minute"])
        self.assertSame("A seven-day trial.", "A 7-day trial.")

    def test_same_number_written_twice_keeps_every_form(self):
        self.assertChange("Meet at 10am.", "Meet at 10.", "numbers", ["10am"], None, context="Call at 10:00.")

    def test_names_that_open_a_block_quote_or_task(self):
        self.assertChange("> Sarah Jones wrote this.", "> Priya Shah wrote this.", "names", ["Sarah Jones"], ["Priya Shah"])
        self.assertSame("Eventually Sarah shipped it.", "Sarah shipped it eventually.")
        self.assertSame("Sarah shipped it eventually.", "Eventually Sarah shipped it.")
        # Trade-off: a single first word is not a name, so this is not seen.
        self.assertSame("- [ ] Sarah sends the deck.", "- [ ] Priya sends the deck.")

    def test_symbols_are_not_names(self):
        self.assertSame("Δt is small.", "The step is small.")
        self.assertSame("We set Δt to 5.", "We set the step to 5.")
        self.assertChange("Ask Иван about it.", "Ask him about it.", "names", ["Иван"], None)

    def test_link_query_fragment_and_slash(self):
        # A link keeps the same link with a query or fragment added; the
        # link as written with the query is still new, or lost.
        self.assertChange("Read https://x.org/a now.", "Read https://x.org/a?utm_source=y now.", "links",
                          None, ["https://x.org/a?utm_source=y"])
        self.assertChange("Read https://x.org/a?utm_source=y now.", "Read https://x.org/a now.", "links",
                          ["https://x.org/a?utm_source=y"], None)
        self.assertSame("See https://x.org/a/.", "See https://x.org/a.")
        # main read the closing bracket and full stop as part of the link.
        self.assertSame("See (https://example.org/a).", "See https://example.org/a.")

    def test_recorded_trade_offs(self):
        # "one" alone is not a fact, so losing it is not reported.
        self.assertSame("Only one user complained.", "Users complained.")
        # "march" in lower case is a verb, so it does not keep the month.
        self.assertChange("Ship in March.", "We march on.", "dates", ["March"], None)

    def test_v_and_a_bare_number_are_not_one_version(self):
        self.assertChange("Use v2.\n\n1. Install.\n2. Run.", "Use v3.\n\n1. Install.\n2. Run.", "versions", ["v2"], ["v3"])
        self.assertChange("Use API v3 with 3 workers.", "Use API v4 with 3 workers.", "versions", ["v3"], ["v4"])
        self.assertSame("Install 3.10.2 now.", "Install v3.10.2 now.")
        self.assertNotIn("versions", bp.compare("Use v3.1 now.", "Use 3.1 now.")["missing"])

    def test_labels_and_sign_offs_are_not_names(self):
        for old, new in [("Thanks for the help.\n\nKind Regards,\nSam", "Thanks for the help.\n\nCheers,\nSam"),
                         ("- **Action Items:** send the deck.", "- Send the deck."),
                         ("Quick Update: the API is live.", "The API is live.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        # A comma with more text after it is not a sign-off, and a greeting
        # still names whoever it greets.
        self.assertChange("Sarah Jones, our lead, shipped.", "Priya Shah, our lead, shipped.", "names",
                          ["Sarah Jones"], ["Priya Shah"])
        self.assertChange("Hi Sam,\n\nThanks for it.", "Hi Priya,\n\nThanks for it.", "names", ["Sam"], ["Priya"])

    def test_one_and_a_unit_in_an_idiom(self):
        for old, new in [("We will get there one day.", "We will get there eventually."),
                         ("Give me one minute to check.", "Give me a moment to check.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        self.assertChange("Sign a one-year contract.", "Sign a contract.", "numbers", ["one-year"], None)
        self.assertChange("It is valid for one year.", "It is valid for a while.", "numbers", ["one year"], None)

    def test_one_and_a_unit_outside_an_idiom_is_a_fact(self):
        for old, new, gone in [("The warranty is one year.", "The warranty is lifetime.", "one year"),
                               ("Refunds take up to one week.", "Refunds are fast.", "one week"),
                               ("Uptime fell by one percent.", "Uptime fell.", "one percent"),
                               ("The trial lasts one day.", "The trial is short.", "one day")]:
            with self.subTest(old=old):
                self.assertChange(old, new, "numbers", [gone], None)

    def test_name_before_a_colon_or_comma_is_still_a_name(self):
        for old, new, gone, came in [
            ("Sam Jones: please review.", "Priya Patel: please review.", "Sam Jones", "Priya Patel"),
            ("- **Sam Jones:** owns the deploy.", "- **Priya Patel:** owns the deploy.", "Sam Jones", "Priya Patel"),
            ("Acme Corp: Q3 results are in.", "Globex Inc: Q3 results are in.", "Acme Corp", "Globex Inc"),
            ("Sarah Jones, Bob Smith.", "Ann Lee, Bob Smith.", "Sarah Jones", "Ann Lee"),
            ("Sam Jones, CEO", "Priya Patel, CEO", "Sam Jones", "Priya Patel"),
            ("Thanks to everyone.\n\nSarah Jones,\nAcme Corp", "Thanks to everyone.\n\nPriya Patel,\nAcme Corp",
             "Sarah Jones", "Priya Patel"),
        ]:
            with self.subTest(old=old):
                self.assertChange(old, new, "names", [gone], [came])
        self.assertSame("Kind Regards,\nSam Jones\nHead of Ops", "Best wishes,\nSam Jones\nHead of Ops")

    def test_month_that_only_moves_keeps_the_run(self):
        for old, new in [("## March Sales Report\n\nX.", "## Sales report for March\n\nX."),
                         ("## March Sales Report\n\nX.", "## Sales Report: March\n\nX."),
                         ("## May Release Notes\n\nX.", "## Release Notes (May)\n\nX."),
                         ("March Update: we shipped.", "Update for March: we shipped."),
                         ("January Acme Corp revenue rose.", "Acme Corp revenue rose in January.")]:
            with self.subTest(old=old, new=new):
                self.assertSame(old, new)
        self.assertChange("March Update: we shipped.", "April Update: we shipped.", "names", ["March Update"], ["April Update"])

    def test_wrapped_quote_closes_before_an_ellipsis(self):
        res = bp.compare('He said "we will ship the build\non Friday!"... then left.',
                         'He said "we will ship the build\non Monday!"... then left.')
        self.assertEqual((res["missing"]["quotes"], res["added"]["quotes"]),
                         (["we will ship the build on Friday!"], ["we will ship the build on Monday!"]))
        self.assertEqual(bp.anchors('She typed "..." and left.')["quotes"], [])

    def test_greeting_to_a_group_is_not_a_name(self):
        for old, new in [("Hi Team,\n\nThe build is green.", "Hi everyone,\n\nThe build is green."),
                         ("Hello World,\n\nThe build is green.", "Hi all,\n\nThe build is green."),
                         ("Dear Sir,\n\nThe build is green.", "Hello,\n\nThe build is green.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)

    def test_quote_that_opens_with_a_spaced_ellipsis(self):
        for old, new, gone, came in [
            ('The memo said "... and then the build failed" yesterday.',
             'The memo said "... and then the build passed" yesterday.',
             "... and then the build failed", "... and then the build passed"),
            ('"... the results were inconclusive," the report said.', '"... the results were clear," the report said.',
             "... the results were inconclusive,", "... the results were clear,"),
        ]:
            with self.subTest(old=old):
                self.assertChange(old, new, "quotes", [gone], [came])
        self.assertEqual(bp.anchors('She typed "..." and left.')["quotes"], [])

    def test_version_number_has_its_own_key(self):
        for old, new, gone, came in [("Version 2 runs on 2 servers.", "v2 runs on several servers.", ["2"], None),
                                     ("We ship v2 next week.", "We ship version 2 to 2 regions next week.", None, ["2"]),
                                     ("We had 2 users. Use v2.", "Use v2.", ["2"], None)]:
            with self.subTest(old=old):
                self.assertChange(old, new, "numbers", gone, came)

    def test_a_and_one_with_a_unit_are_the_same(self):
        for old, new in [("I spent one hour on the report.", "I spent an hour on the report."),
                         ("The warranty is one year.", "The warranty is a year."),
                         ("We need one week to finish.", "We need a week to finish."),
                         ("The warranty is a year.", "The warranty is one year."),
                         ("Hold on one second, I will check.", "Hold on, I will check."),
                         ("One second, I will check.", "Let me check."),
                         ("One minute, please.", "Please wait.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
        self.assertChange("The warranty is one year.", "The warranty is two years.", "numbers", ["one year"], ["two years"])
        self.assertChange("The warranty is one year.", "The warranty is an hour.", "numbers", ["one year"], None)
        # "a year" keeps only a 1 with that unit, not a plain "1".
        self.assertChange("We have 1 server.", "We have servers. It runs for a year.", "numbers", ["1"], None)

    def test_version_word_keeps_a_v_version(self):
        self.assertSame("Use v2 of the API.", "Use version 2 of the API.")
        self.assertSame("Use version 2 of the API.", "Use v2 of the API.")
        self.assertChange("We had 2 users. Use v2.", "Use v2.", "numbers", ["2"], None)

    def test_line_break_is_not_a_range(self):
        self.assertChange("Step 1\n-5 points for late work.", "Step 1\n5 points for late work.", "numbers", ["-5"], ["5"])

    def test_time_does_not_keep_an_unrelated_number(self):
        self.assertChange("We had 9 users. Meet at 9:45.", "Meet at 9:45.", "numbers", ["9"], None)
        self.assertChange("We had 10 users. Meet at 10:00.", "Meet at 10:00.", "numbers", ["10"], None)

    def test_month_and_a_capitalised_word_at_the_start(self):
        for old, new in [("- March Update: shipped export.", "- April Update: shipped export."),
                         ("## March Update", "## April Update"),
                         ("March Revenue rose 5%.", "April Revenue rose 5%.")]:
            with self.subTest(old=old):
                res = bp.compare(old, new)
                self.assertTrue(res["missing"] and res["added"], res)
        self.assertSame("## March Update\n\nX.", "## March update\n\nX.")

    def test_quote_that_opens_with_an_ellipsis(self):
        self.assertChange('She said "...and then we left" quietly.', "She said nothing quietly.", "quotes",
                          ["...and then we left"], None)

    def test_underscore_emphasis_hides_no_facts(self):
        old = "Ask __Sarah Jones__ for _20_ seats by _4 March_, on _v3.1_."
        res = bp.compare(old, "Ask __Tom Hill__ for _30_ seats by _5 March_, on _v3.2_.")
        for side, want in (("missing", ["20", "4 March", "Sarah Jones", "v3.1"]), ("added", ["30", "5 March", "Tom Hill", "v3.2"])):
            self.assertEqual(sorted(x for found in res[side].values() for x in found), want)
        self.assertSame(old, old.replace("_", ""))
        self.assertSame(old.replace("_", ""), old)
        self.assertSame("Ask Sarah Jones.", "Ask _Sarah_ Jones.")
        # An underscore with no partner in its paragraph is part of a name.
        for name in ("_id", "id_"):
            self.assertEqual(bp.compare("Use `id` here.", "Use %s here." % name)["missing"], {"code": ["id"]})
        self.assertEqual(bp._mask_emphasis("_Hi!_, (_a_) _b\n\nc_ and `_d_`"), " Hi! , ( a ) _b\n\nc_ and `_d_`")
        self.assertEqual(bp._mask_emphasis("_see __this___ _id __x_"), " see   this    _id _ x ")
        # A number is a fact with or without a partner.
        for text in ("Limit: _20 calls to `get()`_.", "Pay _20 with __tax___ now.", "Pay _20 now."):
            self.assertChange(text, text.replace("20", "30"), "numbers", ["20"], ["30"])
        text = "Edit my_file_20.py, __init__ and `_a 20_`, or see https://x.org/_a_/_20_."
        self.assertSame(text, text)
        self.assertEqual(bp._mask_underscores("snake_case my_file_20.py"), "snake_case my_file_20.py")
        self.assertChange('He said "use _this_ one" now.', 'He said "use _that_ one" now.', "quotes",
                          ["use _this_ one"], ["use _that_ one"])

    def test_letters_that_only_match_when_case_is_ignored(self):
        for old, new in [("ſeven users", "7 users"), ("SİX users", "6 users"), ("fıve ſix times", "5 6 times"),
                         ("We have 5 mıllion users.", "We have 5 million users."), ("It takes 5 mſ.", "It takes 5 ms."),
                         ("It ships on ſunday.", "It ships on Sunday."), ("At leaſt 20 users", "At least 20 users")]:
            with self.subTest(old=old):
                self.assertSame(old, new)
                self.assertFalse(bp.compare(old, new)["quantity_warnings"])
        self.assertEqual(bp.compare("At leaſt 20 users", "At most 20 users")["quantity_warnings"], ["limit on 20: >= -> <="])
        self.assertChange("ſeven users", "8 users", "numbers", ["ſeven"], ["8"])
        self.assertIn("added", bp.compare("It ships soon.", "It ships on 4 ſeptember."))

    def test_long_quotes(self):
        body = "the build is green and " * 20
        for a, b in (("%sdone", "%slate"), ("%s\nand then\nwe wait, done", "%s\nand then\nwe wait, late")):
            old, new = ('She said "' + x % body + '" today.' for x in (a, b))
            res = bp.compare(old, new)
            self.assertEqual([len(res[side].get("quotes", ())) for side in ("missing", "added")], [1, 1])
            self.assertSame(old, old.replace("\n", " "))

    def test_unpaired_quote_mark_does_not_run_into_the_next_quote(self):
        for filler in ("", "slow " * 50, "slow\n" * 50):
            old = 'The "old plan is %sover. The "new" one starts.' % filler
            self.assertSame(old, old.replace("over", "gone"))
            self.assertChange(old, old.replace("new", "next"), "quotes", ["new"], ["next"])

    def test_code_and_quotes_match_whole_words(self):
        for old, new, kind, gone in [("Run `ls` now.", "It is false.", "code", "ls"),
                                     ("Run `make` now.", "We run cmake_all.", "code", "make"),
                                     ('He said "ship it" now.', "He said worship items.", "quotes", "ship it")]:
            with self.subTest(old=old):
                self.assertChange(old, new, kind, [gone], None)
        self.assertEqual(bp.compare("Use `80` here.", "Use 8080 here.")["missing"], {"code": ["80"]})
        self.assertChange("Use `id` here.", "Use `_id` here.", "code", ["id"], ["_id"])
        self.assertChange("Run `test` now.", "Run `tests` now.", "code", ["test"], ["tests"])
        for old, new in [("Run `ls` now.", "First false, then ls."), ("Run `make` now.", "Run _make_ now."),
                         ("Use `--all`.", "Use tool--all."), ("Merge the `PR`s.", "Merge the PRs."),
                         ("使用`git`命令", "使用git命令"), ('He said "ship it!" now.', "He said ship it!")]:
            with self.subTest(old=old):
                self.assertSame(old, new)

    def test_space_after_currency_symbol(self):
        self.assertChange("It costs £ 20.", "It costs $ 20.", "numbers", ["£ 20"], ["$ 20"])
        self.assertChange("Send 5 $ 10 vouchers.", "Send 6 $ 10 vouchers.", "numbers", ["5"], ["6"])
        self.assertSame("It costs € 20.", "It costs €20.")
        self.assertSame("It costs €\u00a020.", "It costs 20 euros.")

    def test_currency_symbol_after_the_number(self):
        for old, new, gone, came in [("It costs 20€.", "It costs 20£.", "20€", "20£"),
                                     ("It costs 5 €.", "It costs 5 £.", "5 €", "5 £"),
                                     ("We raised 5 million €.", "We raised $5m.", "5 million €", "$5m"),
                                     ("Send 5 $10 vouchers.", "Send 6 $10 vouchers.", "5", "6"),
                                     ("Net changes: 20€ -30£.", "Net changes: 20€ 30£.", "-30£", "30£"),
                                     ("Net changes: 20€ −30€.", "Net changes: 20€ 30€.", "−30€", "30€")]:
            with self.subTest(old=old):
                self.assertChange(old, new, "numbers", [gone], [came])
        for old, new in [("It costs 20€.", "It costs €20."), ("It costs 5 €.", "It costs five euros."),
                         ("It costs 20€-30€.", "It costs €20-€30."), ("Send 5 $10 vouchers.", "Send five $10 vouchers.")]:
            with self.subTest(old=old):
                self.assertSame(old, new)

    def test_year_first_slashed_date(self):
        self.assertChange("It ships on 2025/03/04.", "It ships on 2025/04/03.", "dates", ["2025/03/04"], ["2025/04/03"])
        self.assertSame("It ships on 2025/03/04.", "It ships on 4 March 2025.")

    def test_curly_marks_change_nothing(self):
        def curl(text):
            parts = re.split(r"(```.*?```|`[^`\n]*`)", text, flags=re.DOTALL)
            for i in range(0, len(parts), 2):
                for pattern, mark in ((r"(?<!\w)'(?=\w)", "‘"), ("'", "’"), (r'"(?=\w)', "“"), ('"', "”")):
                    parts[i] = re.sub(pattern, mark, parts[i])
            return "".join(parts)

        sources = sorted((_paths.ROOT / "evals" / "fixtures").glob("*/input.md"))
        self.assertTrue(sources)
        for path in sources:
            text = path.read_text(encoding="utf-8")
            for old, new in ((text, curl(text)), (curl(text), text)):
                with self.subTest(path=path.parent.name):
                    res = bp.compare(old, new)
                    self.assertFalse({k: v for k, v in res.items() if k.endswith("_warnings") and v})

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
    def test_every_warning_family_is_advisory_and_rendered(self):
        cases = {
            "quantity": ("Team $20 and Pro $50.", "Team $50 and Pro $20.",
                         ["possible swap: Team $20 -> $50", "possible swap: Pro $50 -> $20"]),
            "negation": ("We will not renew.", "We will renew."),
            "obligation": ("You must pay.", "You should pay."),
            "deadline": ("Submit before 15 March.", "Submit after 15 March."),
            "condition": ("You qualify if you pay.", "You qualify unless you pay."),
            "certainty": ("It may fail.", "It will fail."),
            "subject": ("Sarah approved the plan.", "Tom approved the plan."),
        }
        families = {key[:-len("_warnings")] for key in bp.compare("", "") if key.endswith("_warnings")}
        self.assertEqual(families, set(cases))
        for kind, (old, new, *want) in cases.items():
            want = want[0] if want else [{"before": old[:-1], "after": new[:-1]}]
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "source.md"
                path.write_text(old, encoding="utf-8")
                edit = new.encode("utf-8")
                for fact in ("missing", "added"):
                    res = run_cli("compare", path, "-", "--json", "--fail-on", fact, stdin=edit)
                    self.assertEqual(res.returncode, 0, res.stderr)
                found = {key: value for key, value in json.loads(res.stdout).items() if key.endswith("_warnings") and value}
                self.assertEqual(found, {kind + "_warnings": want})
                text = run_cli("compare", path, "-", stdin=edit).stdout.decode("utf-8")
                self.assertIn("Check these quantities" if kind == "quantity" else "Check these %s changes" % kind, text)
                for warning in want:
                    self.assertIn("  " + (warning if kind == "quantity" else "{before} -> {after}".format(**warning)), text)

    def test_unreadable_file_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.md"
            bad.write_bytes(b"\xff\xfe not utf-8")
            for path in (str(Path(tmp) / "missing.md"), tmp, str(bad)):
                with self.subTest(path=path):
                    res = run_cli("scan", path, "--fail-on", "artefacts")
                    self.assertEqual(res.returncode, 2, res.stderr)
                    self.assertIn(b"bluepencil:", res.stderr)
                    self.assertNotIn(b"Traceback", res.stderr)

    def run_with_locale(self, *args, stdin=b""):
        # A cp1252 locale, as on Windows, so a fall back to the locale shows.
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, env=env
        )

    def test_stdin_is_utf8(self):
        res = self.run_with_locale("scan", "-", "--fail-on", "artefacts", stdin="reno\u200bvation\n".encode("utf-8"))
        self.assertEqual(res.returncode, 1)
        self.assertEqual(self.run_with_locale("scan", "-", stdin=b"\xff\xfe bad").returncode, 2)

    def test_file_with_byte_order_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bom.md"
            path.write_bytes("\ufeff---\ntitle: Synergy deep dive\n---\n\nThe build is green.\n".encode("utf-8"))
            res = run_cli("scan", str(path), "--fail-on", "patterns")
            self.assertEqual(res.returncode, 0, res.stdout)

    def test_stdin_twice_is_an_error(self):
        self.assertEqual(run_cli("compare", "-", "-", stdin=b"x").returncode, 2)

    def test_context_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("old.md", "Hello."), ("new.md", "Hello. Thanks, Alex"), ("brief.md", "Sign it from Alex.")):
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            old, new, brief = (str(Path(tmp) / n) for n in ("old.md", "new.md", "brief.md"))
            self.assertEqual(run_cli("compare", old, new, "--fail-on", "added").returncode, 1)
            res = run_cli("compare", old, new, "--context", brief, "--fail-on", "added")
            self.assertEqual(res.returncode, 0, res.stdout)
            res = run_cli("compare", old, new, "--context", "-", "--fail-on", "added", stdin=b"Sign it from Alex.")
            self.assertEqual(res.returncode, 0, res.stdout)


class NegationTests(unittest.TestCase):
    def test_contracted_negatives(self):
        for negative, positive in (
            ("We can't export", "We can export"),
            ("We won’t renew", "We will renew"),
            ("It isn't ready", "It is ready"),
            ("Exports aren’t enabled", "Exports are enabled"),
            ("It wasn't ready", "It was ready"),
            ("We weren't late", "We were late"),
            ("We don't store logs", "We do store logs"),
            ("It doesn't work", "It does work"),
            ("She didn't sign", "She did sign"),
            ("We couldn't pay", "We could pay"),
            ("We mightn't pay", "We might pay"),
            ("We shan't pay", "We shall pay"),
            ("You shouldn't pay", "You should pay"),
            ("You wouldn't pay", "You would pay"),
            ("I haven't paid", "I have paid"),
            ("She hasn't paid", "She has paid"),
            ("She hadn't paid", "She had paid"),
            ("We **MUSTN’T** share", "We must share"),
        ):
            with self.subTest(negative=negative):
                for old, new in ((negative, positive), (positive, negative)):
                    self.assertEqual(negations(old + ".", new + "."),
                                     [{"before": old, "after": new}])

    def test_quoted_contraction_does_not_hide_another_negation(self):
        for word in ("‘can’t’", "‘cannot’", '"won\'t"'):
            old = "We did not use the word " + word
            new = "We did use the word " + word
            self.assertEqual(negations(old, new), [{"before": old, "after": new}])

    def test_contractions_keep_negation_exclusions(self):
        for old, new in (
            ("We can’t export.", "We cannot export."),
            ("We won't renew.", "We will not renew."),
            ("We don't just sell.", "We do just sell."),
            ("We can't export. We cannot export.", "We can export."),
            ("We can't say we won't renew.", "We can say we will renew."),
            ("We don't store logs.", "We do not store logs."),
            ("We ain't ready.", "We are ready."),
        ):
            with self.subTest(old=old):
                self.assertFalse(negations(old, new))

    def test_added_and_removed_not(self):
        old = "We do not store logs. Exports are enabled."
        new = "Exports are not enabled. We do store logs."
        result = bp.compare(old, new)
        self.assertEqual(result["negation_warnings"], [
            {"before": "We do not store logs", "after": "We do store logs"},
            {"before": "Exports are enabled", "after": "Exports are not enabled"},
        ])
        for warning in result["negation_warnings"]:
            self.assertIn("{before} -> {after}".format(**warning), bp.render_compare(result))
        self.assertFalse(result["missing"] or result["added"])

    def test_clause_and_line_break(self):
        self.assertEqual(negations("We ship; you must\nnot pay.", "We wait; you must pay."),
                         [{"before": "you must not pay", "after": "you must pay"}])

    def test_ambiguous_and_unrelated_changes(self):
        positive = "We do store logs."
        negative = "We do not store logs."
        for other in (positive, negative + " " + negative, negative + " " + positive,
                      "We do not only store logs.", "We do not store files.",
                      "We do store not logs.", "We do not not store logs."):
            self.assertFalse(negations(other, positive), other)
            self.assertFalse(negations(positive, other), other)
        for word in ("only", "just", "merely", "even"):
            self.assertFalse(negations("We do not %s store logs." % word,
                                                   "We do %s store logs." % word))
        self.assertFalse(negations((negative + " ") * 3, positive))
        self.assertFalse(negations("Logs are not kept if users have not opted in.",
                                               "Logs are kept if users have opted in."))
        for template in ("```\n%s\n```", "`%s`", "<!-- %s -->"):
            self.assertFalse(negations(template % negative, template % positive))

    def test_many_underscores_that_never_close(self):
        # Each took several seconds before the patterns had a limit.
        for text in ("_a before " * sample_size(5000), "Sam a" + "_" * sample_size(40000) + "b c d"):
            start = time.process_time()
            bp.compare(text, text + "x")
            self.assertLess(time.process_time() - start, 3.0)

    def test_clause_boundaries(self):
        for separator in (" and ", ", but ", " while ", ", ", " | "):
            with self.subTest(separator=separator):
                self.assertTrue(negations("We wait" + separator + "we cannot ship.",
                                                      "We can ship."))

    def test_plain_affirmative(self):
        for negative, positive in (
            ("We do not share", "We share"),
            ("We don’t store logs", "We store logs"),
            ("I don't agree", "I agree"),
            ("YOU do **not** pay", "You pay"),
            ("They do not do this", "They do this"),
        ):
            for old, new in ((negative, positive), (positive, negative)):
                with self.subTest(old=old, new=new):
                    self.assertEqual(bp.compare(old + ".", new + ".")["negation_warnings"],
                                     [{"before": old, "after": new}])

    def test_plain_affirmative_exclusions(self):
        for old, new in (
            ("We do not share.", "We share. We share."),
            ("We do not share. We share.", "We share."),
            ("We do not share.", "We share. We do not share."),
            ("We do not share. We don't share.", "We share."),
            ("Don't you agree? You don't agree.", "You agree."),
            ("Don't you agree? Don't you agree? You don't agree.", "You agree."),
            ("We do not only share.", "We only share."),
            ("We do not share.", "They share."),
            ("We do not share files.", "We share photos."),
            ("We do check if they cannot pay.", "We check if they can pay."),
            ("We do share.", "We share."),
            ("Users do not pay.", "Users pay."),
        ):
            with self.subTest(old=old, new=new):
                self.assertFalse(negations(old, new))
                self.assertFalse(negations(new, old))

    def test_short_verbs(self):
        for negative, positive in (
            ("We're not ready", "We're ready"), ("We’re not ready", "We are ready"), ("We are not ready", "We're ready"),
            ("They've not paid", "They've paid"), ("They'll not pay", "They will pay"), ("I'm not sure", "I am sure"),
            ("It's not ready", "It is ready"), ("It's not been tested", "It has been tested"),
            ("Sam's not ready", "Sam's ready"), ("He'd not pay", "He'd pay"), ("Let's not wait", "Let's wait"),
        ):
            for old, new in ((negative, positive), (positive, negative)):
                with self.subTest(old=old, new=new):
                    self.assertEqual(negations(old + ".", new + "."), [{"before": old, "after": new}])
        for old, new in (("We're ready.", "We are ready."), ("It's ready.", "It is ready."),
                         ("We're not ready. We're ready.", "We are ready."), ("Sam's not ready.", "Sam's plan is ready.")):
            self.assertFalse(negations(old, new))
            self.assertFalse(negations(new, old))
        for word in ("just", "only", "merely", "even"):
            self.assertFalse(negations("We're not %s fast." % word, "We're %s fast." % word))

    def test_imperative_after_a_box_or_bracket(self):
        for old, new in (("- [ ] Do not restart it", "- [ ] Restart it"), ("(Do not restart it.)", "(Restart it.)"),
                         ("- [x] (Don't restart it)", "- [x] (Restart it)")):
            self.assertEqual(len(negations(old, new)), 1, old)
            self.assertEqual(len(negations(new, old)), 1, old)
            self.assertFalse(negations(old, old.replace("Don't", "Do not")))
        self.assertFalse(negations("- [ ] Do not just share", "- [ ] Just share"))

    def test_imperative_negation(self):
        for negative, positive in (
            ("Do not share", "Share"),
            ("Don't send files", "Send files"),
            ("DON’T send files", "Send files"),
            ("Do **not** share", "Do share"),
            ("Do not do this", "Do this"),
        ):
            for old, new in ((negative, positive), (positive, negative)):
                with self.subTest(old=old, new=new):
                    self.assertEqual(negations(old + ".", new + "."),
                                     [{"before": old, "after": new}])

    def test_imperative_exclusions(self):
        for old, new in (
            ("Do not share.", "Do not share. Share."),
            ("Share. Do not share.", "Share."),
            ("Do not share.", "Share. Share."),
            ("Do not share. Don't share.", "Share."),
            ("Do not just share.", "Just share."),
            ("Do not share files.", "Share photos."),
            ("Do check whether we cannot share.", "Check whether we can share."),
        ):
            with self.subTest(old=old, new=new):
                self.assertFalse(negations(old, new))
                self.assertFalse(negations(new, old))

    def test_markdown_and_case(self):
        for marker in ("*", "**", "_", "__"):
            old = "> We do %snot%s\n> store logs." % (marker, marker)
            self.assertTrue(negations(old, "we do **store** logs."))
        self.assertFalse(negations("We do ~~not~~ ship.", "We do ship."))
        self.assertFalse(negations("You must not call `free()` twice.",
                                               "You must call `init()` twice."))

    def test_prose_after_masked_content(self):
        for prefix in ("See https://example.org. ", "See https://example.org, ", "<!-- note --> "):
            with self.subTest(prefix=prefix):
                self.assertTrue(negations(prefix + "We do not store logs.",
                                                      prefix + "We do store logs."))

    def test_hidden_character_cleanup(self):
        self.assertTrue(negations("We do not store\u200b logs.", "We do store logs."))
        self.assertEqual(bp._printable("👩‍💻"), "👩‍💻")

    def test_compare_escapes_terminal_controls(self):
        for char in ("\x1b", "\x9b", "\u202e"):
            old = "We do not store logs%s." % char
            result = bp.compare(old, old.replace("not ", ""))
            self.assertTrue(result["negation_warnings"])
            self.assertNotIn(char, bp.render_compare(result))


class ObligationTests(unittest.TestCase):
    def test_strength_changes(self):
        for old, new in [("You must notify us", "You should notify us"),
                         ("You **should** report defects", "You must report defects"),
                         ("You must **sign in**", "You should **sign in**"),
                         ("You mustn’t **share logs**", "You should not **share logs**"),
                         ("You must (if asked) show ID", "You should (if asked) show ID"),
                         ("You mustn’t share logs", "You should not share logs")]:
            for source, edit in [(old, new), (new, old)]:
                result = bp.compare(source + ".", edit + ".")
                self.assertEqual(result["obligation_warnings"], [{"before": source, "after": edit}])
                self.assertFalse(result["negation_warnings"])
                self.assertIn(source + " -> " + edit, bp.render_compare(result))

    def test_competing_negation(self):
        cases = [
            ("On weekdays, you must pay. On weekends, you should not pay.", "On weekends, you should pay."),
            ("You must report if the door is open. You should report if the door is not open.",
             "You should report if the door is open."),
            ("On weekdays, you must **sign in**. On weekends, you should **not sign in**.",
             "On weekends, you should **sign in**."),
        ]
        for full, short in cases:
            for old, new in [(full, short), (short, full)]:
                with self.subTest(old=old, new=new):
                    result = bp.compare(old, new)
                    self.assertTrue(result["negation_warnings"])
                    self.assertFalse(result["obligation_warnings"])

    def test_skip_ambiguous_or_unmatched_duties(self):
        for old, new in [("You must pay. You should pay.", "You should pay."),
                         ("You must pay.", "You should pay. You should pay."),
                         ("You must pay.", "They should pay."),
                         ("You must not pay.", "You should pay."),
                         ("You must pay.", "You may pay."),
                         ("You must pay.", "You must pay."),
                         ("You must pay.", "You should pay now."),
                         ("You must call `send`.", "You should call `send`."),
                         ("You must say we should pay.", "You should say we should pay.")]:
            with self.subTest(old=old, new=new):
                self.assertFalse(bp.compare(old, new)["obligation_warnings"])


class DeadlineTests(unittest.TestCase):
    def test_reversals(self):
        for date in ("15 March", "March 15, 2026", "Monday", "2026-03-15", "March", "03/15/2026"):
            for a, b in [("before", "after"), ("after", "before")]:
                old = f"Submit {a} {date}"
                new = f"Submit {b} {date}"
                with self.subTest(old=old):
                    result = bp.compare(old + ".", new + ".")
                    self.assertEqual(result["deadline_warnings"], [{"before": old, "after": new}])
                    self.assertIn(old + " -> " + new, bp.render_compare(result))

    def test_normalized_clauses(self):
        old = "On request, submit **before** Friday."
        new = "On request, submit AF\u200bTER Friday."
        self.assertEqual(bp.compare(old, new)["deadline_warnings"],
                         [{"before": "submit **before** Friday", "after": "submit AF\u200bTER Friday"}])

    def test_emphasis_and_complete_dates(self):
        for date in ("**2026-03-15**", "__03/15/2026__", "**March 15, 2026**", "Monday, March 2, 2026"):
            old = f"Pay _before_ {date}"
            new = f"Pay __after__ {date}"
            with self.subTest(date=date):
                self.assertEqual(bp.compare(old, new)["deadline_warnings"], [{"before": old, "after": new}])
        old = "Pay before Monday, March 2, 2026. Pay before Monday, March 9, 2026."
        new = old.replace("before", "after", 1)
        self.assertEqual(bp.compare(old, new)["deadline_warnings"],
                         [{"before": "Pay before Monday, March 2, 2026", "after": "Pay after Monday, March 2, 2026"}])

    def test_different_dates_do_not_compete(self):
        old = "Pay before Monday, March 2, 2026. Do not pay after Monday, March 9, 2026."
        new = "Pay after Monday, March 2, 2026."
        result = bp.compare(old, new)
        self.assertFalse(result["negation_warnings"])
        self.assertEqual(result["deadline_warnings"],
                         [{"before": "Pay before Monday, March 2, 2026", "after": new[:-1]}])

    def test_competing_changes(self):
        for old, new, kind in [
            ("Pay before May 5, 2026. Do not pay after May 5, 2026.", "Pay after May 5, 2026.", "negation"),
            ("For A, pay before Monday. For B, do not pay after Monday.", "For B, pay after Monday.", "negation"),
            ("You must pay before Monday. You should pay after Monday.", "You must pay after Monday.", "obligation"),
        ]:
            for source, edit in [(old, new), (new, old)]:
                result = bp.compare(source, edit)
                self.assertTrue(result[kind + "_warnings"])
                self.assertFalse(result["deadline_warnings"])

    def test_skip_ambiguous_or_unmatched_dates(self):
        for old, new in [
            ("Pay before Monday. Pay _before_ Monday.", "Pay after Monday."),
            ("Pay before Monday, March **2**, 2026.", "Pay after Monday, March **9**, 2026."),
            ("Pay before Monday, March 2, 2026.", "Pay after Monday, March 9, 2026."),
            ("Pay before March 15, **2025**.", "Pay after March 15, **2026**."),
            ("Pay before Monday. Pay after Monday.", "Pay after Monday."),
            ("Pay before Monday.", "Pay after Monday. Pay after Monday."),
            ("Pay before March 15, 2025.", "Pay after March 15, 2026."),
            ("Pay before Monday.", "Pay after Tuesday."),
            ("Pay before Monday.", "File after Monday."),
            ("Pay before Monday.", "Pay before Monday."),
            ("Pay before lunch on Friday.", "Pay after lunch on Friday."),
            ("Pay before Monday or after Friday.", "Pay after Monday or after Friday."),
            ("Run `job` before Monday.", "Run `job` after Monday."),
        ]:
            with self.subTest(old=old, new=new):
                self.assertFalse(bp.compare(old, new)["deadline_warnings"])


class ConditionTests(unittest.TestCase):
    def test_reversals(self):
        for a, b in (("You qualify if you pay", "You qualify unless you pay"),
                     ("**If** you pay", "Unless you pay"),
                     ("You qualify only if you pay", "You qualify if you pay"),
                     ("Only if you pay", "If you pay"),
                     ("You qualify (only if you pay)", "You qualify (if you pay)"),
                     ('"Only if you pay"', '"If you pay"'),
                     ("You qualify—only if you pay", "You qualify—if you pay"),
                     ("**Only if you earn $1,000**", "**If you earn $1,000**"),
                     ("**Only if** you pay", "If you pay")):
            for old, new in ((a, b), (b, a)):
                with self.subTest(old=old):
                    result = bp.compare(old + ", we ship.", new + ", we ship.")
                    self.assertEqual(result["condition_warnings"], [{"before": old, "after": new}])
                    self.assertIn(old + " -> " + new, bp.render_compare(result))

    def test_exclusions(self):
        for old, new in (
            ("If paid. If paid.", "Unless paid."),
            ("If paid.", "Unless paid. If paid."),
            ("If paid if due.", "Unless paid if due."),
            ("If paid.", "Unless due."),
            ("If paid.", "IF paid."),
            ("Only if.", "Only unless."),
            ("Not only if paid.", "Not if paid."),
            ("We ship not only if paid.", "We ship not if paid."),
            ("We ship only if paid.", "We ship if approved."),
            ("If paid. Only if paid.", "If paid."),
            ("Only if paid.", "If paid. If paid."),
            ("Only if paid unless exempt.", "If paid unless exempt."),
            ("Members-only if paid.", "Members- if paid."),
            ("Only if paid.", "Unless paid."),
            ("`If paid`", "`Unless paid`"),
            ("You qualify if you earn $1,000.", "You qualify unless you earn $1,500."),
            ("notify_if paid", "notify_unless paid"),
        ):
            with self.subTest(old=old):
                self.assertFalse(bp.compare(old, new)["condition_warnings"])

    def test_boundaries(self):
        for prefix, marker in (("Use plan A. ", ""), ("Ask Acme Inc. ", ""), ("Use plan A. ", "_"), ("", "__")):
            for a, b in (("If", "Unless"), ("Unless", "If")):
                old = marker + a + " you earn $1,000"
                new = marker + b + " you earn $1,000"
                end = ", apply." + marker
                result = bp.compare(prefix + old + end, prefix + new + end)
                self.assertEqual(result["condition_warnings"], [{"before": old, "after": new}])

    def test_emphasis_after_abbreviations(self):
        for prefix, a, b in (
            ("Ask Acme Inc. ", "**If** you pay", "Unless you pay"),
            ("Use plan A. ", "_If you earn $1,000_", "_Unless you earn $1,000_"),
        ):
            for old, new in ((a, b), (b, a)):
                result = bp.compare(prefix + old + ", apply.", prefix + new + ", apply.")
                self.assertEqual(result["condition_warnings"], [{"before": old, "after": new}])

    def test_export_restriction(self):
        prefix = "Only admins can export reports, and "
        old = "only if the owner enables exports"
        new = "if the owner enables exports"
        result = bp.compare(prefix + old + ".", prefix + new + ".")
        self.assertEqual(result["condition_warnings"], [{"before": old, "after": new}])

    def test_competing_changes(self):
        for kind, original, edited in (
            ("negation", "We ship unless you do not pay", "We ship unless you do pay"),
            ("obligation", "You must pay unless exempt", "You should pay unless exempt"),
            ("deadline", "Pay unless due after Monday", "Pay unless due before Monday"),
        ):
            other = edited.replace("unless", "if")
            source = other + ". " + original
            for old, new, a, b in ((source, edited, original, edited), (edited, source, edited, original)):
                result = bp.compare(old, new)
                self.assertFalse(result["condition_warnings"])
                self.assertEqual(result[kind + "_warnings"], [{"before": a, "after": b}])

    def test_invisible_tags_in_text(self):
        tag = chr(0xE0061)
        report = bp.render_compare(bp.compare("If you pay" + tag, "Unless you pay"))
        self.assertNotIn(tag, report)
        self.assertIn(r"If you pay\U000e0061 -> Unless you pay", report)


class CertaintyTests(unittest.TestCase):
    def test_changes(self):
        for possible, certain in [
            ("The bug may cause data loss", "The bug will cause data loss"),
            ("The bug may cause data loss", "The bug causes data loss"),
            ("Exports might fail", "Exports fail"),
            ("This could affect exports", "This will affect exports"),
            ("It **may** fail", "It’ll fail"),
            ("The API MAY retry", "The API retries"),
            ("The key may not work", "The key won’t work"),
            ("The key may not work", "The key doesn’t work"),
            ("Exports mightn't finish", "Exports do not finish"),
            ("The build may be broken", "The build is broken"),
            ("Logs may not be complete", "Logs aren't complete"),
            ("The job may have access", "The job has access"),
            ("The patch may have caused the outage", "The patch caused the outage"),
            ("The patch may have caused the outage", "The patch has caused the outage"),
            ("The key may have been exposed", "The key was exposed"),
            ("The update may ship in May", "The update will ship in May"),
            ("The update may ship in May", "The update ships in May"),
            ("It may fail if you don't pay", "It fails if you don't pay"),
            ("It may fail if you don't pay", "It will fail if you do not pay"),
            ("It may be broken", "It's broken"),
            ("They may not be offline", "They’re not offline"),
            ("The job may re-run", "The job re-runs"),
            ("May cause drowsiness", "Will cause drowsiness"),
            ("May cause drowsiness", "Causes drowsiness"),
        ]:
            for old, new in [(possible, certain), (certain, possible)]:
                with self.subTest(old=old, new=new):
                    result = bp.compare(old + ".", new + ".")
                    self.assertEqual(result["certainty_warnings"], [{"before": old, "after": new}])
                    self.assertIn(old + " -> " + new, bp.render_compare(result))

    def test_verb_after_a_clause_break(self):
        for template in ("The bug corrupts files and %s data loss.", "The bug is rare but %s data loss.",
                         "The bug, in rare cases, %s data loss."):
            for certain in ("will cause", "causes", "cause"):
                with self.subTest(template=template, certain=certain):
                    old, new = template % "may cause", template % certain
                    self.assertEqual(bp.compare(old, new)["certainty_warnings"],
                                     [{"before": "may cause data loss", "after": certain + " data loss"}])

    def test_clause_reported_as_a_deadline_is_not_reported_again(self):
        result = bp.compare("You may pay after Monday, and you pay before Monday",
                            "You pay after Monday, and you may pay before Monday")
        self.assertEqual(result["deadline_warnings"], [
            {"before": "You may pay after Monday", "after": "you may pay before Monday"},
            {"before": "you pay before Monday", "after": "You pay after Monday"},
        ])
        self.assertFalse(result["certainty_warnings"])

    def test_skip_ambiguous_or_unrelated_changes(self):
        for old, new in [
            ("When might exports fail?", "When will exports fail?"),
            ("What could cause this?", "What causes this?"),
            ("If so, could we export?", "If so, will we export?"),
            ("**When may it ship?**", "**When will it ship?**"),
            ("It may fail.", "It fails?"),
            ('"When might it ship?" she asked.', '"When will it ship?" she asked.'),
            ("May revenue fell by 5%.", "Revenue fell by 5%."),
            ("In 2025, May revenue fell.", "In 2025, revenue fell."),
            ("It iſn't ready.", "It is ready."),
            ("İSN'T ready.", "Is ready."),
            ("It may fail.", "It fails. It does not fail."),
            ("It may fail.", "It won't fail."),
            ("SHIPS IN MAY 2026.", "SHIPS IN 2026."),
            ("It may fail.", "It might fail."),
            ("It will fail.", "It fails."),
            ("It may fail.", "It may fail."),
            ("It may fail. It fails.", "It fails."),
            ("It may fail. It does not fail.", "It fails."),
            ("It may fail. It might fail.", "It will fail."),
            ("It may fail.", "It fails. It fails."),
            ("It may fail.", "It may fail. It fails."),
            ("It may fail.", "They will fail."),
            ("It may fail.", "It will fail today."),
            ("It may not fail.", "It will fail."),
            ("It may fail if they could log in.", "It will fail if they could log in."),
            ("May we export?", "Will we export?"),
            ("In May we ship.", "In we ship."),
            ("It may call `free()`.", "It will call `init()`."),
            ("You may.", "You will."),
        ]:
            with self.subTest(old=old, new=new):
                self.assertFalse(bp.compare(old, new)["certainty_warnings"])
                self.assertFalse(bp.compare(new, old)["certainty_warnings"])


class SubjectTests(unittest.TestCase):
    def test_changed_first_word(self):
        for old, new in [("Sarah approved the budget.", "Tom approved the budget."),
                         ("- **Sarah** approved the budget", "- **Tom** approved the budget"),
                         ("Sarah's budget was late.", "Tom's budget was late."),
                         ("Build fails on Linux.", "Deployment fails on Linux."),
                         ("Emily approved the budget.", "Tom approved the budget.")]:
            with self.subTest(old=old):
                changes = bp.compare(old, new)
                self.assertEqual(len(changes["subject_warnings"]), 1)
                self.assertIn("Check these subject changes", bp.render_compare(changes))
        self.assertEqual(bp.compare("Sarah approved it.", "Tom approved it.")["subject_warnings"],
                         [{"before": "Sarah approved it", "after": "Tom approved it"}])

    def test_exclusions(self):
        for old, new in [
            ("Click the save button.", "Press the save button."), ("Finally we shipped it.", "Eventually we shipped it."),
            ("Restart Docker right now.", "Reboot Docker right now."), ("Several users reported it.", "Multiple users reported it."),
            ("Therefore results improved a lot.", "Thus results improved a lot."),
            ("The team approved it.", "Our team approved it."), ("sarah approved it.", "Sarah approved it."),
            ("Quickly restart Docker now.", "Restart Docker now."), ("Sarah approved it.", "Tom rejected it."),
            ("Sarah approved it. Priya approved it.", "Tom approved it."), ("Sarah ran `a` today.", "Tom ran `a` today."),
        ]:
            with self.subTest(old=old):
                self.assertEqual(bp.compare(old, new)["subject_warnings"], [])


    def test_curly_apostrophe(self):
        for old, new in [("Users' plans renew.", "Users’ plans renew."), ("O'Neil approved it.", "O’Neil approved it."),
                         ("'Sarah approved it.'", "‘Sarah approved it.’")]:
            self.assertEqual(bp.compare(old, new)["subject_warnings"], [])
        self.assertEqual(bp.compare("Sarah's plan doesn't renew.", "Tom’s plan doesn’t renew.")["subject_warnings"],
                         [{"before": "Sarah's plan doesn't renew", "after": "Tom’s plan doesn’t renew"}])

    def test_swapped_values_are_not_changed_subjects(self):
        result = bp.compare("Sarah approved it. Team costs $20. _Pro_ costs $50, and it works.",
                            "Tom approved it. Team costs $50. _Pro_ costs $20, and it works.")
        self.assertEqual(len(result["quantity_warnings"]), 2)
        self.assertEqual(result["subject_warnings"], [{"before": "Sarah approved it", "after": "Tom approved it"}])
        result = bp.compare("Team costs $20. Pro costs $50. Team costs $200 a year.",
                            "Team costs $50. Pro costs $20. Basic costs $200 a year.")
        self.assertEqual(result["subject_warnings"],
                         [{"before": "Team costs $200 a year", "after": "Basic costs $200 a year"}])
        # A sentence that only shares a clause with the swap is still checked.
        for name in ("Mia", "Tom"):
            old = "Sarah paid $20, and got a key. Tom paid $50, and got a key. Sarah paid $20, and got a pass."
            new = "Sarah paid $50, and got a key. Tom paid $20, and got a key. %s paid $20, and got a pass." % name
            want = ["Sarah paid $20, and got a pass", name + " paid $20, and got a pass"]
            self.assertEqual(bp.compare(old, new)["subject_warnings"], [dict(zip(("before", "after"), want))])
            self.assertEqual(bp.compare(new, old)["subject_warnings"], [dict(zip(("before", "after"), want[::-1]))])


class QuantityTests(unittest.TestCase):
    def test_curly_apostrophe(self):
        for old, new, want in [
            ("It doesn't cover 30 days.", "It doesn’t cover 30 users.", ["counted noun: 30 days -> 30 users"]),
            ("Team can't cost $20. Pro can't cost $50.", "Team can’t cost $50. Pro can’t cost $20.",
             ["possible swap: Team can't cost $20 -> $50", "possible swap: Pro can't cost $50 -> $20"]),
            ("It’s up to 20 users. We have 20 staff.", "It's at least 20 users. We have 20 staff.",
             ["limit on it’s 20 users: <= -> >="]),
            ("Send 5 users' files.", "Send 5 users’ files.", []),
        ]:
            with self.subTest(old=old):
                self.assertEqual(bp.compare(old, new)["quantity_warnings"], want)

    def test_counted_noun_in_a_table_row(self):
        old = "| Plan | Size |\n| --- | --- |\n| Team | 5 users |\n| Pro | 9 users |"
        self.assertEqual(bp.compare(old, old.replace("9 users", "9 teams"))["quantity_warnings"],
                         ["counted noun: 9 users -> 9 teams"])
        self.assertFalse(bp.compare(old, old)["quantity_warnings"])

    def test_swapped_prices(self):
        old = "The Team plan costs $20. The Pro plan costs $50."
        new = "The Team plan costs $50. The Pro plan costs $20."
        result = bp.compare(old, new)
        self.assertEqual(len(result["quantity_warnings"]), 2)
        self.assertIn("possible swap: The Team plan costs $20 -> $50", bp.render_compare(result))
        self.assertEqual(bp.compare("Team costs 20€. Pro costs 30 pounds.", "Team costs 30 pounds. Pro costs 20€.")["quantity_warnings"],
                         ["possible swap: Team costs 20€ -> 30 pounds", "possible swap: Pro costs 30 pounds -> 20€"])
        for a, b in (("Team costs 20€. Pro costs 30 pounds.", "Team costs 30 pounds. Pro costs 20€."),
                     ("Sam paid $20, and left. Tom paid 30 pounds, and left.", "Sam paid 30 pounds, and left. Tom paid $20, and left.")):
            self.assertEqual(len(bp.compare(a, b)["quantity_warnings"]), 2)
            self.assertFalse(bp.compare(a, b)["subject_warnings"])
        # The currency may be named once for both.
        a, b = "We charge adults 20 euros and children 10.", "We charge adults 10 euros and children 20."
        for a, b in ((a, b), (b, a)):
            self.assertEqual(len(bp.compare(a, b)["quantity_warnings"]), 2)
        self.assertEqual(bp.compare("We pay up to 20€ per hour.", "We pay at least 20 per hour.")["quantity_warnings"],
                         ["limit on 20: <= -> >="])
        reordered = "The Pro plan costs $50. The Team plan costs $20."
        self.assertFalse(bp.compare(old, reordered)["quantity_warnings"])

        for edit in (old, old.replace("$20", "$25")):
            result = bp.compare(old, edit)
            self.assertFalse(result["quantity_warnings"])
            self.assertNotIn("Check these quantities", bp.render_compare(result))

    def test_swap_context(self):
        for old in ("Team $20, and Pro $50.", "| Team | $20 |\n| Pro | $50 |"):
            new = old.replace("$20", "$XX").replace("$50", "$20").replace("$XX", "$50")
            warnings = bp.compare(old, new)["quantity_warnings"]
            self.assertEqual(len(warnings), 2)
            self.assertNotIn("and Pro", warnings[1])
        for old, new in (("Prices: $20, $50.", "Prices: $50, $20."),
                         ("Team $20 for 5. Pro $50 for 5.", "Team $50 for 5. Pro $20 for 5.")):
            self.assertFalse(bp.compare(old, new)["quantity_warnings"])

    def test_limit_subjects(self):
        old = "Up to 20 users can join Team. At least 20 users must join Pro."
        new = "At least 20 users can join Team. Up to 20 users must join Pro."
        self.assertEqual(len(bp.compare(old, new)["quantity_warnings"]), 2)
        self.assertEqual(len(bp.compare(old, old.replace("Up to", "At least"))["quantity_warnings"]), 1)
        self.assertEqual(bp.compare("Up to 20 users.", "20 users.")["quantity_warnings"],
                         ["limit on 20: <= -> unspecified"])
        self.assertEqual(bp.compare("Up to **20%**.", "At least about 20 percent.")["quantity_warnings"],
                         ["limit on 20%: <= -> >="])

    def test_plain_mentions_do_not_mask_changed_limits(self):
        for source, edit in (
            ("Teams of up to 20 users get 5 projects.", "Teams of at least 20 users get 5 projects."),
            ("You can invite up to 20 users.", "Invite at least 20 users."),
        ):
            staff = "We have 20 staff. "
            warnings = bp.compare(staff + source, staff + edit)["quantity_warnings"]
            self.assertEqual(len(warnings), 1)
            self.assertIn("<= -> >=", warnings[0])

    def test_counted_nouns(self):
        for old, new, warning in [
            ("Pay within 7 days.", "Pay within 7 business days.", "7 days -> 7 business days"),
            ("Pay within 7 working days of the invoice.", "Pay within 7 days of the invoice.", "7 working days -> 7 days"),
            ("It covers 30 days.", "It covers 30 users.", "30 days -> 30 users"),
            ("We have 5 million users.", "We have 5 million visits.", "5 million users -> 5 million visits"),
            ("Pay $20 within 7 days.", "Pay $20 within 7 weekdays.", "7 days -> 7 weekdays"),
            ("Up to 5 people can join.", "Up to 5 teams can join.", "5 people -> 5 teams"),
            ("Allow 7 business days.", "Allow 7 business hours.", "7 business days -> 7 business hours"),
            ("Hire 3 senior engineers now.", "Hire 3 senior designers now.", "3 senior engineers -> 3 senior designers"),
            ("Every day 5 users sign up.", "Every day 5 teams sign up.", "5 users -> 5 teams"),
            ("Send Alice 5 users today.", "Send Alice 5 teams today.", "5 users -> 5 teams"),
            ("Invite 5 people.", "Invite 5 children.", "5 people -> 5 children"),
            ("Submit 5 forms today.", "Submit 5 photos today.", "5 forms -> 5 photos"),
        ]:
            with self.subTest(old=old):
                self.assertEqual(bp.compare(old, new)["quantity_warnings"], ["counted noun: " + warning])
        for old, new in [
            ("Create 20 shared calendars.", "Create 20 calendars."), ("It has 5 calender views.", "It has 5 calendar views."),
            ("It has 5 user.", "It has 5 users."), ("It took 2 hours.", "It took 2."), ("Step 2 is done.", "Step 2 was done."),
            ("Chapter 3 explains the setup.", "Chapter 3 describes the setup."), ("Phase 2 starts in May.", "Phase 2 begins in May."),
            ("Windows 11 needs it.", "Windows 11 requires it."), ("There are 3 famous reasons.", "There are 3 key reasons."),
            ("There are 3 key reasons.", "There are 3 main reasons."), ("We shipped 3 features.", "We shipped 3 features early."),
            ("We fixed 12 bugs quickly.", "We fixed 12 bugs fast."),
            ("In 2024 sales grew.", "In 2024 revenue grew."), ("On 4 March we met.", "On 4 March staff met."),
            ("Open 9-5 daily.", "Open 9-6 daily."), ("It costs 50 dollars.", "It costs 50 euros."),
            ("It took 2 hours.", "It took 2 days."), ("5 users left. 5 users left.", "5 teams left."),
        ]:
            with self.subTest(old=old):
                self.assertEqual(bp.compare(old, new)["quantity_warnings"], [])

    def test_negated_limits(self):
        for phrase in ("not under", "not below", "not fewer than", "no fewer than", "no less than", "a minimum of"):
            self.assertFalse(bp._quantity_warnings(phrase + " 20", "at least 20"))
            self.assertEqual(bp._quantity_warnings(phrase + " 20", "less than 20"), ["limit on 20: >= -> <"])
        for phrase in ("not over", "not above", "a maximum of"):
            self.assertFalse(bp._quantity_warnings(phrase + " 20", "at most 20"))
            self.assertEqual(bp._quantity_warnings(phrase + " 20", "over 20"), ["limit on 20: <= -> >"])
        self.assertEqual(bp._quantity_warnings("not exactly 20", "exactly 20"), ["limit on 20: != -> ="])

    def test_limits(self):
        old = "We support up to 20 users."
        for phrase in ("at least", "under", "over"):
            result = bp.compare(old, old.replace("up to", phrase))
            self.assertIn("limit on 20", bp.render_compare(result))
        for phrase in ("at most", "no more than", "not more than"):
            self.assertFalse(bp.compare(old, old.replace("up to", phrase))["quantity_warnings"])
        self.assertFalse(bp.compare("`up to 20`", "`at least 20`")["quantity_warnings"])


if __name__ == "__main__":
    unittest.main()
