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

    # One test for each kind of fact, so that they can run in parallel.
    def test_many_distinct_links(self):
        self.assertDiffFast(lambda i: "See https://example.org/p%d/q now." % i)

    def test_many_distinct_versions(self):
        self.assertDiffFast(lambda i: "Use v%d.%d.%d here." % (i // 100, i % 100, i % 7))

    def test_many_distinct_dates(self):
        months = ["January", "March", "June", "October"]
        self.assertDiffFast(lambda i: "It ships on %d %s %d." % (i % 28 + 1, months[i % 4], 1000 + i))

    def test_many_distinct_names(self):
        self.assertDiffFast(lambda i: "We asked %s about it." % self._name(i))

    def assertDiffFast(self, sentence):
        text = "\n\n".join(map(sentence, range(sample_size(6000))))
        a, raw = bp.anchors(text), bp._fact_prep(text).raw
        start = time.process_time()
        self.assertEqual(bp._diff_anchors(a, a, raw), {})
        self.assertLess(time.process_time() - start, 2.0)

    def test_many_fences_on_list_lines(self):
        # Each one looks ahead for its closing fence.
        n = sample_size(16000)
        closed, nested = "- ~~~\n  ~~~\n" * n, "\n".join(" " * (i % 400) + "- ```y" for i in range(n // 4))
        for text in (closed, nested):
            start = time.process_time()
            bp.prepare(text)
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
