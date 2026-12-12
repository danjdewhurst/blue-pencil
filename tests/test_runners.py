import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT
import blind
import run


class TestCodex(unittest.TestCase):
    def attempt(self, enabled, events, status=0):
        def execute(cmd, cwd, **kwargs):
            self.assertEqual(cmd[:2], ["codex", "exec"])
            self.assertIn("workspace-write", cmd)
            self.assertIn("--ignore-user-config", cmd)
            self.assertTrue(any("enabled=false" in arg for arg in cmd))
            skill = cwd / ".agents/skills/blue-pencil/SKILL.md"
            self.assertEqual(skill.exists(), enabled)
            if enabled:
                self.assertEqual(skill.read_bytes(), (ROOT / "skills/blue-pencil/SKILL.md").read_bytes())
            (cwd / "output.md").write_text("edit", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, status, "\n".join(map(json.dumps, events)), "")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run.subprocess, "run", execute):
            trace = run.run_one(run.FIXTURES / "ui-proofread", Path(tmp), "model", enabled, 1, "codex")
            note = (Path(tmp) / "ui-proofread.note.md").read_text(encoding="utf-8")
            return trace, note

    def test_observe_use_and_keep_final_note(self):
        events = [
            {"type": "item.completed", "item": {"type": "command_execution", "exit_code": 0,
             "command": "cat .agents/skills/blue-pencil/SKILL.md && python3 scripts/bluepencil.py"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}},
            {"type": "turn.completed"},
        ]
        trace, note = self.attempt(True, events)
        self.assertNotIn("error", trace)
        self.assertTrue(trace["skill_used"])
        self.assertTrue(trace["script_used"])
        self.assertEqual(note, "Done.")

    def test_baseline_and_failed_read(self):
        events = [{"type": "item.completed", "item": {"type": "command_execution", "exit_code": None,
                   "command": "cat .agents/skills/blue-pencil/SKILL.md"}}, {"type": "turn.completed"}]
        trace, _ = self.attempt(False, events)
        self.assertFalse(trace["skill_used"])
        self.assertNotIn("error", trace)

    def test_written_output_cannot_hide_failure(self):
        for events, status in [([], 0), ([{"type": "turn.failed"}], 0), ([{"type": "turn.completed"}], 1)]:
            trace, _ = self.attempt(False, events, status)
            self.assertIn("error", trace)


class TestBlind(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.on, self.off, self.dest = [Path(tmp.name) / d for d in ("on", "off", "ballot")]
        for folder, text in [(self.on, "first"), (self.off, "second")]:
            folder.mkdir()
            (folder / "traces.json").write_text(json.dumps([
                {"fixture": "ui-proofread", "skill_enabled": folder == self.on}
            ]), encoding="utf-8")
            (folder / "ui-proofread.md").write_text(text, encoding="utf-8")
            (folder / "stale.md").write_text("stale", encoding="utf-8")

    def test_private_key_tracks_both_orders(self):
        for swap in (0, 1):
            dest = self.dest / str(swap)
            with mock.patch.object(blind.secrets, "randbelow", return_value=swap):
                blind.prepare(self.on, self.off, dest)
            key = json.loads((dest / "skill-key.json").read_text(encoding="utf-8"))
            ballot = (dest / "ballot.txt").read_text(encoding="utf-8")
            self.assertEqual(key["ui-proofread"], "AB"[swap])
            self.assertIn(key["ui-proofread"] + "\n\nfirst", ballot)
            self.assertNotIn("stale", ballot)
            self.assertNotIn("skill_enabled", ballot)
            with self.assertRaises(FileExistsError):
                blind.prepare(self.on, self.off, dest)

    def test_reject_bad_pairs(self):
        with self.assertRaises(ValueError):
            blind.prepare(self.off, self.on, self.dest)
        for traces in ([], [{"fixture": "ui-proofread", "error": "timeout"}]):
            (self.off / "traces.json").write_text(json.dumps(traces), encoding="utf-8")
            with self.assertRaises(ValueError):
                blind.prepare(self.on, self.off, self.dest)
