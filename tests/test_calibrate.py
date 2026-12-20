import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT


class TestCalibrationOrder(unittest.TestCase):
    def test_parallel_report_matches_serial(self):
        with tempfile.TemporaryDirectory() as cache:
            for book_id in (37134, 205, 1080, 3176):
                text = "It is important to note that book %d has a title. " % book_id
                Path(cache, "pg%d.txt" % book_id).write_text(text + "This is a sentence. " * 100, encoding="utf-8")
            cmd = [sys.executable, str(ROOT / "scripts/calibrate.py"), "--cache", cache, "--jobs"]
            serial = subprocess.check_output([*cmd, "1"])
            self.assertIn(b"4 chunks", serial)
            self.assertIn(b"Strunk:", serial)
            self.assertLess(serial.index(b"Strunk:"), serial.index(b"Thoreau:"))
            self.assertEqual(subprocess.check_output([*cmd, "2"]), serial)
