import unittest

import _paths  # noqa: F401
import bluepencil as bp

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


if __name__ == "__main__":
    unittest.main()
