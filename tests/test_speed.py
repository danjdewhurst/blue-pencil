"""Speed checks. scripts/test.py runs TestScaling without other test workers."""

import time
import unittest

from _support import sample_size
import bluepencil as bp


class TestSpeed(unittest.TestCase):
    """Inputs that were quadratic. Each took seconds to minutes; the bounds are
    loose so that a slow CI runner does not fail them. They limit CPU time, so
    that other test workers do not count."""

    def assertFast(self, func, arg, bound=3.0):
        start = time.process_time()
        func(arg)
        self.assertLess(time.process_time() - start, bound)

    def test_long_line_in_a_code_fence(self):
        self.assertFast(bp.scan, "Intro.\n\n```\n" + "x" * sample_size(50000) + "\n```\n")

    def test_long_hyphenated_token(self):
        self.assertFast(bp.scan, "word-" * sample_size(10000))
        self.assertFast(bp.scan, "it's-" * sample_size(10000))

    def test_sentence_split_without_a_break(self):
        # About 25 s before the fix.
        self.assertFast(bp.sentences, "see fig. one. " * sample_size(20000))

    def test_heading_of_spaces(self):
        self.assertFast(bp.scan, "## " + " " * sample_size(80000) + "\n\n#")

    def test_many_bidi_marks_on_one_line(self):
        self.assertFast(bp._hidden_chars, bp.prepare("a\u200e" * sample_size(200000)))

    def test_many_unclosed_comments(self):
        self.assertFast(bp.scan, "<!--" * sample_size(40000))
        self.assertFast(bp.scan, "`<!--` " * sample_size(20000))

    def test_many_distinct_facts_are_fast(self):
        months = ["January", "March", "June", "October"]
        count = sample_size(6000)
        texts = {
            "links": "\n\n".join("See https://example.org/p%d/q now." % i for i in range(count)),
            "versions": "\n\n".join("Use v%d.%d.%d here." % (i // 100, i % 100, i % 7) for i in range(count)),
            "dates": "\n\n".join("It ships on %d %s %d." % (i % 28 + 1, months[i % 4], 1000 + i) for i in range(count)),
            "names": "\n\n".join("We asked %s about it." % self._name(i) for i in range(count)),
        }
        for kind, text in texts.items():
            with self.subTest(kind=kind):
                a, raw = bp.anchors(text), bp._fact_text(text)
                start = time.process_time()
                self.assertEqual(bp._diff_anchors(a, a, raw), {})
                self.assertLess(time.process_time() - start, 2.0)

    @staticmethod
    def _name(i):
        """A distinct two-word name for each i: "Baca Dedo"."""
        syl = ["".join("bcdfghklmn"[int(c)] + "aeiou"[int(c) % 5] for c in s).capitalize() for s in ("%04d" % i, "%04d" % (9999 - i))]
        return " ".join(syl)


class TestScaling(unittest.TestCase):
    """Linear time: four times the input takes about four times as long. The
    quadratic loop took sixteen times as long."""

    def test_many_paragraphs_with_hits(self):
        # Short runs are too noisy for a timing ratio. Check the hits
        # instead and leave the scaling assertion to full-size runs.
        if sample_size(3200) < 3200:
            n = sample_size(12800)
            self.assertEqual(len(bp.scan("Experts agree.\n\n" * n)["patterns"]), n)
            return

        # CPU time and the best of five, so that other work on the machine
        # does not count.
        small = min(self.seconds(3200) for _ in range(5))
        large = []
        while len(large) < 5:
            large.append(self.seconds(12800))
            # The best can only fall, so a run under the limit settles it.
            if large[-1] / small < 8:
                return
        self.fail("%.3f s for 3200 paragraphs, but %.3f s for 12800" % (small, min(large)))

    @staticmethod
    def seconds(n):
        text = "Experts agree.\n\n" * n
        start = time.process_time()
        bp.scan(text)
        return time.process_time() - start
