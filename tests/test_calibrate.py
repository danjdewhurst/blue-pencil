import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT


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
                Path(cache, "pg%d.txt" % book_id).write_text(text, encoding="utf-8")
            cmd = [sys.executable, str(ROOT / "scripts/calibrate.py"), "--cache", cache, "--show", "4", "--jobs"]
            serial = run_report([*cmd, "1"])
            self.assertIn(b"4 chunks", serial)
            examples = " | ".join(f"{author}: {phrase}" for _, author, phrase in books)
            self.assertIn(examples.encode(), serial)
            self.assertEqual(run_report([*cmd, "2"]), serial)
