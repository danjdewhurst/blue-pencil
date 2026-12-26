"""Check the local commands without launching the suite inside itself."""

import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT


class TestWorkflow(unittest.TestCase):
    def test_filter_distinguishes_empty_pass_and_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tests").mkdir()
            (root / "scripts").mkdir()
            runner = root / "scripts/test.py"
            runner.write_bytes((ROOT / "scripts/test.py").read_bytes())
            (root / "tests/test_sample.py").write_text(
                "import unittest\n"
                "class Sample(unittest.TestCase):\n"
                "    def test_good(self): pass\n"
                "    def test_bad(self): self.fail()\n", encoding="utf-8")
            for pattern, status in [("missing", 5), ("good", 0), ("bad", 1)]:
                with self.subTest(pattern=pattern):
                    result = subprocess.run([sys.executable, str(runner), "-k", pattern],
                                            capture_output=True, timeout=15)
                    self.assertEqual(result.returncode, status, result.stderr)
                    if status == 5:
                        self.assertIn(b"No tests matched", result.stderr)

    def test_checks_stop_at_first_failure(self):
        script = str(ROOT / "scripts/check.py")
        main = runpy.run_path(script)["main"]
        expected = [
            mock.call([sys.executable, "scripts/test.py"], cwd=ROOT),
            mock.call([sys.executable, "evals/check.py", "--all", "evals/examples"], cwd=ROOT),
            mock.call([sys.executable, "skills/blue-pencil/scripts/bluepencil.py", "scan",
                       "README.md", "--fail-on", "artefacts"], cwd=ROOT),
        ]
        for statuses in ([7], [0, 2], [0, 0, 1], [0, 0, 0]):
            with self.subTest(statuses=statuses), mock.patch.object(sys, "argv", [script]), \
                    mock.patch("subprocess.call", side_effect=statuses) as run:
                self.assertEqual(main(), statuses[-1])
                self.assertEqual(run.call_args_list, expected[:len(statuses)])
