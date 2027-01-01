import contextlib
import importlib.util
import io
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT

BOOK = "Header\n*** START OF THE BOOK ***\n%s\n*** END OF THE BOOK ***\nLicence\n"


def run_report(cmd, timeout=30):
    # Workers inherit the output handles. Stop the whole tree on timeout.
    with subprocess.Popen(cmd, start_new_session=os.name == "posix",
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        try:
            output, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], timeout=10)
            raise
        if proc.returncode:
            raise AssertionError(output.decode(errors="replace"))
        return output


class TestCalibrationOrder(unittest.TestCase):
    def test_parallel_report_matches_serial(self):
        with tempfile.TemporaryDirectory() as cache:
            books = [
                (37134, "Strunk", "It is important to note"),
                (205, "Thoreau", "It should be noted"),
                (1080, "Swift", "It goes without saying"),
                (3176, "Twain", "Needless to say"),
            ]
            for book_id, _, phrase in books:
                text = phrase + " that the book has a title. " + "This is a sentence. " * 100
                Path(cache, "pg%d.txt" % book_id).write_text(BOOK % text, encoding="utf-8")
            cmd = [sys.executable, str(ROOT / "scripts/calibrate.py"), "--cache", cache, "--show", "4", "--jobs"]
            serial = run_report([*cmd, "1"])
            self.assertIn(b"4 chunks", serial)
            examples = " | ".join(f"{author}: {phrase}" for _, author, phrase in books)
            self.assertIn(examples.encode(), serial)
            self.assertEqual(run_report([*cmd, "2"]), serial)


class TestCalibrate(unittest.TestCase):
    """scripts/calibrate.py without the network."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("calibrate", ROOT / "scripts" / "calibrate.py")
        self.cal = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cal)

    def test_fetch_keeps_only_whole_books(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp, "new")

            def fetch(body):
                with mock.patch.object(self.cal.urllib.request, "urlopen", return_value=io.BytesIO(body.encode())):
                    return self.cal.fetch(1, cache)

            for body in ("<h1>Error</h1>", "*** START ***\nPart of a book", "The end\n*** END ***", "*** END ***\n*** START ***"):
                with self.subTest(body=body):
                    with self.assertRaisesRegex(SystemExit, r"/pg1\.txt is not a whole Gutenberg book"):
                        fetch(body)
                    self.assertFalse(cache.exists())
            self.assertEqual(fetch(BOOK % "Text"), "Text\n")
            # The second call reads the cache.
            self.assertEqual(fetch("<h1>Error</h1>"), "Text\n")
            (cache / "pg1.txt").write_text("<h1>Error</h1>", encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "Delete it"):
                fetch(BOOK % "Text")

    def test_counts_chunks_with_a_cluster(self):
        metrics = {"words": 100, "sentence_cv": 0.5, "em_dashes_per_1000": 0, "tricolons": 0}
        results = iter([
            {"metrics": metrics, "clusters": [{"ids": ["S1"]}, {"ids": ["S2"]}, {"ids": ["P3"]}], "artefacts": [], "patterns": [], "notes": []},
            {"metrics": metrics, "clusters": [], "artefacts": [], "patterns": [], "notes": []},
        ])
        with mock.patch.object(self.cal, "BOOKS", {1: "Test, A Book"}), \
                mock.patch.object(self.cal, "fetch", return_value=""), \
                mock.patch.object(self.cal, "chunks", return_value=["one", "two"]), \
                mock.patch.object(self.cal.bp, "scan", side_effect=lambda text: next(results)), \
                mock.patch.object(sys, "argv", ["calibrate.py"]), \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            self.cal.main()
        self.assertIn("Chunks with a cluster: 1 (50.0%)", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
