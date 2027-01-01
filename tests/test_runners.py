import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT
import blind
import run


class TestCodex(unittest.TestCase):
    def attempt(self, enabled, events, status=0):
        def execute(cmd, cwd, *rest):
            self.assertEqual(cmd[:2], ["codex", "exec"])
            self.assertIn("workspace-write", cmd)
            self.assertIn("--ignore-user-config", cmd)
            self.assertEqual(cmd[-4:-1], ["--model", "model", "--"])
            self.assertEqual(cmd[cmd.index("--disable") + 1], "plugins")
            for flag in ("--strict-config", "--ephemeral", "--json",
                         "sandbox_workspace_write.exclude_slash_tmp=true",
                         "sandbox_workspace_write.exclude_tmpdir_env_var=true"):
                self.assertIn(flag, cmd)
            skill = cwd / ".agents/skills/blue-pencil/SKILL.md"
            self.assertEqual(skill.exists(), enabled)
            if enabled:
                self.assertFalse(list(skill.parent.rglob("__pycache__")))
                self.assertEqual(skill.read_bytes(), (ROOT / "skills/blue-pencil/SKILL.md").read_bytes())
            (cwd / "output.md").write_text("edit", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, status, "\n".join(map(json.dumps, events)), "")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run, "run_cli", execute):
            trace = run.run_one(run.FIXTURES / "ui-proofread", Path(tmp), "model", enabled, 1, "codex")
            note = (Path(tmp) / "ui-proofread.note.md").read_text(encoding="utf-8")
            return trace, note

    def test_observe_use_and_keep_final_note(self):
        events = [
            {"type": "item.completed", "item": {"type": "command_execution", "exit_code": 0,
             "command": "cat .agents/skills/blue-pencil/SKILL.md && python3 scripts/bluepencil.py"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}},
            {"type": "item.completed", "item": None},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Wait", "phase": "commentary"}},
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

    def test_disable_user_copies(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(Path, "home", return_value=Path(tmp)), \
                mock.patch.dict(os.environ, CODEX_HOME=str(Path(tmp) / "custom")):
            path = Path(tmp) / ".agents/skills/blue-pencil/SKILL.md"
            path.parent.mkdir(parents=True)
            if os.name != "nt":
                path.symlink_to(ROOT / "skills/blue-pencil/SKILL.md")
            cmd = run.codex_command(Path(tmp), {"brief": "- edit"}, "m", False)
            config = next(arg for arg in cmd if arg.startswith("skills.config="))
            for candidate in (path, path.resolve(), Path(tmp) / "custom/skills/blue-pencil/SKILL.md"):
                self.assertIn("path=%s,enabled=false" % json.dumps(str(candidate), ensure_ascii=False), config)

    def test_failure_detail(self):
        trace, _ = self.attempt(False, [{"type": "turn.failed", "error": {"message": "failed turn"}}])
        self.assertIn("failed turn", trace["error"])

    def test_written_output_cannot_hide_failure(self):
        for events, status in [([], 0), ([{"type": "turn.failed"}], 0), ([{"type": "turn.completed"}], 1)]:
            trace, _ = self.attempt(False, events, status)
            self.assertIn("error", trace)


class TestRunCli(unittest.TestCase):
    """run_cli with real processes."""

    # A tool that holds a socket open, so that the test sees when it dies.
    TOOL = "import socket, sys, time; s = socket.create_connection(('127.0.0.1', int(sys.argv[1]))); time.sleep(60)"
    # Claude Code gives each tool its own session. The CLI ends first if nothing kills it.
    CLI = ("import os, subprocess, sys, time; "
           "subprocess.Popen([sys.executable, '-c', *sys.argv[1:]], start_new_session=os.name == 'posix', "
           "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(30)")

    def setUp(self):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        self.server.settimeout(10)
        self.cmd = [sys.executable, "-c", self.CLI, self.TOOL, str(self.server.getsockname()[1])]

    def assertDies(self, tool):
        with tool:
            tool.settimeout(10)
            try:
                self.assertEqual(tool.recv(1), b"")
            except ConnectionError:
                pass  # Windows resets the connection of a killed process

    def test_input_and_output(self):
        echo = "import sys; d = sys.stdin.buffer.read(); sys.stdout.buffer.write(d + b'\\xff'); sys.stderr.write('e'); sys.exit(3)"
        # The long prompt does not fit in a pipe.
        for prompt in (None, "caf\u00e9" * 50000):
            with self.subTest(prompt=prompt and prompt[:4]):
                proc = run.run_cli([sys.executable, "-c", echo], None, 60, prompt)
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (3, (prompt or "") + "\ufffd", "e"))

    def test_timeout_kills_the_tools(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run, "codex_command", return_value=self.cmd):
            trace = run.run_one(run.FIXTURES / "ui-proofread", Path(tmp), "model", False, 3, "codex")
        self.assertEqual(trace, {"fixture": "ui-proofread", "error": "timed out after 3s"})
        self.assertDies(self.server.accept()[0])

    def test_failed_taskkill_still_kills_the_cli(self):
        proc = mock.Mock(pid=1)
        for error in (OSError("missing"), subprocess.TimeoutExpired("taskkill", 10)):
            with mock.patch.object(run.os, "name", "nt"), mock.patch.object(run.subprocess, "run", side_effect=error):
                run.kill_tree(proc)
        self.assertEqual(proc.kill.call_count, 2)

    def test_ctrl_c_kills_the_tools(self):
        tools = []

        def call(job):
            if job == "ctrl-c":
                tools.append(self.server.accept()[0])
                raise KeyboardInterrupt
            return run.run_cli(self.cmd, None, 60)

        with self.assertRaises(KeyboardInterrupt):
            run.run_pool(2, call, ["ctrl-c", "cli"])
        self.assertDies(tools[0])
        self.assertFalse(run.STOP.is_set())


class TestArguments(unittest.TestCase):
    def test_cli_requirements(self):
        for args, available in [([], "codex"), (["--model", "m"], "codex"), (["--model", "m"], "claude")]:
            with mock.patch.object(sys, "argv", ["run.py", "--agent", "codex", *args]), \
                    mock.patch.object(run.shutil, "which", side_effect=lambda name: name == available), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                run.main()

    def test_codex_without_claude(self):
        def attempt(fx, folder, model, enabled, timeout, agent):
            self.assertEqual(agent, "codex")
            filename = fx.name + ".md"
            (folder / filename).write_bytes((ROOT / "evals/examples" / filename).read_bytes())
            return {"fixture": fx.name, "skill_used": enabled}

        for enabled, model, label in [(True, "../a/b", "_a_b"), (False, "..", "model-no-skill")]:
            args = ["run.py", "--agent", "codex", "--model", model, "--no-judge", "ui-proofread"]
            if not enabled:
                args.append("--no-skill")
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run, "ROOT", Path(tmp)), \
                    mock.patch.object(sys, "argv", args), mock.patch.object(run, "run_one", attempt), \
                    mock.patch.object(run.shutil, "which", side_effect=lambda name: name == "codex"), \
                    contextlib.redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(run.main(), 0)
                self.assertIn("Observed skill use: %d/1" % enabled, buf.getvalue())
                path = Path(tmp) / "evals/out" / label / "traces.json"
                trace, = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual((trace["agent"], trace["model"], trace["skill_enabled"]), ("codex", model, enabled))


class TestBlind(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.on, self.off, self.dest = [Path(tmp.name) / d for d in ("on", "off", "ballot")]
        for folder, text in [(self.on, "first"), (self.off, "second")]:
            folder.mkdir()
            self.traces(folder, [{"fixture": "ui-proofread"}, {"fixture": "plan-prices"},
                                 {"fixture": "review-landing-page", "error": "timeout"},
                                 {"fixture": "review-clean"},
                                 {"fixture": "churn-report"}])
            (folder / "ui-proofread.md").write_text(text, encoding="utf-8")
            (folder / "plan-prices.md").write_text("same", encoding="utf-8")
            (folder / "stale.md").write_text("stale", encoding="utf-8")

    def traces(self, folder, items):
        data = [dict({"skill_enabled": folder == self.on, "agent": "codex", "model": "m"}, **row)
                for row in items]
        (folder / "traces.json").write_text(json.dumps(data), encoding="utf-8")

    def test_private_key_tracks_both_orders(self):
        for swap in (0, 1):
            dest = self.dest / str(swap)
            with mock.patch.object(blind.secrets, "randbelow", return_value=swap):
                blind.prepare(self.on, self.off, dest)
            path = dest / "private/skill-key.json"
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            key = json.loads(path.read_text(encoding="utf-8"))
            ballot = (dest / "reader/ballot.txt").read_text(encoding="utf-8")
            self.assertEqual(key, {"ui-proofread": "AB"[swap], "plan-prices": "identical"})
            self.assertIn(key["ui-proofread"] + "\n\nfirst", ballot)
            for excluded in ("stale", "skill_enabled", "plan-prices", "review-landing-page", "review-clean", "churn-report"):
                self.assertNotIn(excluded, ballot)
            with self.assertRaises(FileExistsError):
                blind.prepare(self.on, self.off, dest)

    def test_identical_and_review_only(self):
        for folder in (self.on, self.off):
            self.traces(folder, [{"fixture": "review-landing-page"}])
        with self.assertRaises(ValueError):
            blind.prepare(self.on, self.off, self.dest)
        for folder in (self.on, self.off):
            self.traces(folder, [{"fixture": "plan-prices"}])
        blind.prepare(self.on, self.off, self.dest)
        self.assertFalse((self.dest / "reader").exists())

    def test_reject_bad_pairs(self):
        for pair in [(self.off, self.on), (self.on, self.on)]:
            with self.assertRaises(ValueError):
                blind.prepare(*pair, self.dest)
        row = {"fixture": "ui-proofread"}
        other = {"fixture": "plan-prices"}
        for name in ("churn-report", "review-landing-page"):
            self.traces(self.off, [row, other, {"fixture": name}, {"fixture": name}])
            with self.assertRaisesRegex(ValueError, "duplicate fixture"):
                blind.prepare(self.on, self.off, self.dest)
        for items in ([], [row], [row, row], [{"fixture": "../x"}], [dict(row, error="timeout"), other],
                      [dict(row, model="other"), dict(other, model="other")]):
            self.traces(self.off, items)
            with self.assertRaises(ValueError):
                blind.prepare(self.on, self.off, self.dest)
        (self.off / "traces.json").write_text(json.dumps([row, other]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "skill setting"):
            blind.prepare(self.on, self.off, self.dest)
        self.traces(self.off, [row, other])
        (self.off / "ui-proofread.md").write_text(" ", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "empty output"):
            blind.prepare(self.on, self.off, self.dest)
