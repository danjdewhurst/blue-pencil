#!/usr/bin/env python3
"""Run every fixture through Claude Code or Codex, then check.

Each fixture runs in its own temporary folder with input.md. Claude
Code starts with none of your own settings, skills, or CLAUDE.md
(--setting-sources ""), loads this repository as a plugin (--plugin-dir),
and must find and use the skill from its description alone, the way a real
session would. The finished text is read from output.md and the model's
reply is kept as the change note. A second model then lists any claim in
the output that the source and brief do not support, since string checks
cannot see an invented opinion or a hope restated as a fact.

    python3 evals/run.py                          # all fixtures, default model
    python3 evals/run.py --repeat 3 churn-report review-landing-page
    python3 evals/run.py --model claude-opus-5-5 launch-email pr-reply
    python3 evals/run.py --no-skill --out evals/out/baseline   # without the skill

Codex can run shell commands and read outside the workspace. For skill runs
it gets a copy under .agents/skills. User instructions and rules can apply.
The judge uses Claude. Outputs land in evals/out/<label>/,
which git ignores. Read the outputs as well as the pass count: the checks
catch lost facts, inventions, and leftover patterns, not whether the prose
is good.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "evals" / "fixtures"
sys.path.insert(0, str(ROOT / "evals"))
import check  # noqa: E402

# Set on Ctrl-C. It tells the worker threads to stop their CLIs.
STOP = threading.Event()

TOOLS = "Read Write Edit Glob Grep Skill Bash(python3:*)"

JUDGE_PROMPT = """You check an edit for invented content. Below are a BRIEF, the SOURCE text, and the OUTPUT that an editor produced from them.

List every claim in OUTPUT that neither SOURCE nor BRIEF states or directly implies. Count:
- a fact, number, name, date, cause, or result that is new
- an opinion, feeling, hope, thanks, apology, joke, or next step the writer never expressed
- a claim made stronger or more certain than the source made it: a hope or possibility stated as a fact, "may" become "does", "some" become "all", a hedge or condition dropped, a new qualifier such as "mainly" or "only"

Do not count: content that was removed; inflated or promotional wording restated at a smaller, plainer size ("underscores the pivotal role of" becoming "points to a role for"); changes of register such as contractions or a greeting the genre needs; gap markers in square brackets; rewording that keeps the meaning; a subject line or heading that only summarises the text.

<brief>
{brief}
</brief>

<source>
{source}
</source>

<output>
{output}
</output>

Think briefly if you need to, then end your reply with a JSON array of short strings, one per invented or changed claim, quoting the output. End with [] if there are none."""


def kill_tree(proc):
    """Kill a CLI and the processes below it. A tool that left the tree can
    survive: one whose parent has ended, or any tool if taskkill fails."""
    if os.name != "posix":
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        proc.kill()  # in case taskkill failed: the caller waits for the CLI to end
        return
    # Claude Code starts each tool in its own session, so the CLI's process
    # group does not hold them all. Find the rest by their parents.
    try:
        rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        rows = ""
    pairs = [tuple(map(int, row.split())) for row in rows.splitlines()]
    tree = [proc.pid]
    for parent in tree:
        tree += [pid for pid, ppid in pairs if ppid == parent]
    for pid in tree:
        for kill in (os.killpg, os.kill):
            try:
                kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass  # it has ended, or it does not lead a group


def run_cli(cmd, cwd, timeout, prompt=None):
    """subprocess.run, but a timeout or Ctrl-C also stops the tools the CLI started."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(
        cmd, cwd=cwd, stdin=subprocess.DEVNULL if prompt is None else subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        start_new_session=os.name == "posix",
    ) as proc:
        while True:
            try:
                # Wake each second. The CLI has its own session, so Ctrl-C does not reach it.
                stdout, stderr = proc.communicate(prompt, timeout=min(1, max(0, deadline - time.monotonic())))
                return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                prompt = None  # communicate keeps the input from the first call
                if STOP.is_set():
                    kill_tree(proc)
                    raise KeyboardInterrupt from None
                if time.monotonic() >= deadline:
                    kill_tree(proc)
                    raise


def judge(fixture: Path, out_dir: Path, model: str, timeout: int) -> tuple:
    """Ask a model for claims in the output that the source does not support.

    Returns (claims, error). Both are None when the fixture needs no judge or has
    no output to judge; claims is None with an error when the judge did not answer.
    """
    checks = json.loads((fixture / "checks.json").read_text(encoding="utf-8"))
    out_path = out_dir / (fixture.name + ".md")
    if not check.judged(fixture) or not out_path.exists():
        return None, None
    prompt = JUDGE_PROMPT.format(
        brief=checks.get("brief", ""),
        source=(fixture / "input.md").read_text(encoding="utf-8"),
        output=out_path.read_text(encoding="utf-8"),
    )
    error = "no answer"
    with tempfile.TemporaryDirectory(prefix="bp-judge-") as tmp:
        for _ in range(2):
            # The prompt holds the model's output, which can be longer than
            # one command-line argument may be, so it goes on stdin.
            try:
                proc = run_cli(
                    ["claude", "-p", "--setting-sources", "", "--model", model, "--tools", ""], tmp, timeout, prompt,
                )
            except subprocess.TimeoutExpired:
                error = "timed out after %ds" % timeout
                continue
            except OSError as e:
                error = "could not start the judge: %s" % e
                break
            detail = ": " + proc.stderr.strip()[-200:] if proc.stderr.strip() else ""
            if proc.returncode != 0:
                error = "the judge exited with status %d%s" % (proc.returncode, detail)
                continue
            claims = last_json_array(proc.stdout)
            if claims is not None:
                (out_dir / (fixture.name + ".claims.json")).write_text(json.dumps(claims, indent=2), encoding="utf-8")
                return claims, None
            error = "no JSON array of strings ends the reply%s" % detail
    return None, error


def last_json_array(text: str):
    """The JSON array of strings that ends text, or None.

    The reply must end with the array, after any whitespace and a closing code
    fence. Prose after it ("[] ... but the output adds a claim") or a malformed
    final array gives None, not an earlier array such as a "[]" the judge wrote
    while it was still thinking: a judge error must not pass a fixture.
    """
    text = re.sub(r"\s*```\s*\Z", "", text.rstrip()).rstrip()
    if not text.endswith("]"):
        return None
    end = len(text) - 1
    start = text.rfind("[", 0, end)
    while start != -1:
        try:
            value = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            start = text.rfind("[", 0, start)
            continue
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return value
        return None
    return None


def prompt_for(checks: dict) -> str:
    target = "your review" if checks.get("mode") == "review" else "the finished text"
    return "%s\n\nThe text is in input.md. Write %s to output.md, with nothing else in that file." % (checks["brief"], target)


def codex_command(work, checks, model, use_skill):
    # Disable the standard user installs even when the user config is ignored.
    home = Path.home()
    roots = (home / ".agents", Path(os.environ.get("CODEX_HOME") or home / ".codex"))
    disabled = []
    for root in roots:
        path = root / "skills" / "blue-pencil" / "SKILL.md"
        for candidate in {path, path.resolve()}:
            disabled.append("{path=%s,enabled=false}" % json.dumps(str(candidate), ensure_ascii=False))
    if use_skill:
        shutil.copytree(ROOT / "skills" / "blue-pencil", work / ".agents/skills/blue-pencil",
                        ignore=shutil.ignore_patterns("__pycache__"))
    return ["codex", "exec", "--ignore-user-config", "--strict-config", "--disable", "plugins",
            "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
            "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
            "-c", "skills.config=[%s]" % ",".join(sorted(set(disabled))),
            "--ephemeral", "--skip-git-repo-check", "--json", "--sandbox", "workspace-write",
            "--model", model, "--", prompt_for(checks)]


def codex_event(ev, trace):
    """Count visible, successful commands as evidence of use."""
    kind = ev.get("type")
    if kind in ("turn.completed", "turn.failed"):
        trace["is_error"] = kind == "turn.failed"
    if kind == "turn.failed":
        return (ev.get("error") or {}).get("message")
    if kind != "item.completed":
        return
    item = ev.get("item") or {}
    if item.get("type") == "agent_message":
        return item.get("text") if item.get("phase") != "commentary" else None
    if item.get("type") == "command_execution":
        cmd = item.get("command", "").replace("\\", "/")
        trace["tools"].append(cmd[:160])
        if item.get("exit_code") == 0:
            if "blue-pencil/SKILL.md" in cmd:
                trace["skill_used"] = True
            if "bluepencil.py" in cmd:
                trace["script_used"] = True


def claude_event(ev, trace, note):
    """Record tool use and the result. Return the change note so far."""
    if ev.get("type") == "assistant":
        for block in ev.get("message", {}).get("content", []):
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            inp = json.dumps(block.get("input", {}))
            trace["tools"].append("%s %s" % (block.get("name"), inp[:160]))
            if block.get("name") == "Skill" and "blue-pencil" in inp:
                trace["skill_used"] = True
            if block.get("name") == "Read" and "blue-pencil" in inp and "SKILL.md" in inp:
                trace["skill_used"] = True
            if block.get("name") == "Bash" and "bluepencil.py" in inp:
                trace["script_used"] = True
    elif ev.get("type") == "result":
        note = ev.get("result") or ""
        trace["cost_usd"] = ev.get("total_cost_usd")
        trace["turns"] = ev.get("num_turns")
        trace["is_error"] = bool(ev.get("is_error"))
    return note


def run_one(fixture: Path, out_dir: Path, model: str, use_skill: bool, timeout: int, agent: str = "claude") -> dict:
    checks = json.loads((fixture / "checks.json").read_text(encoding="utf-8"))
    # Clear the last run's files first, so a run that writes nothing cannot
    # pass on the output, note, or claims of an earlier one.
    for suffix in (".md", ".note.md", ".claims.json"):
        (out_dir / (fixture.name + suffix)).unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="bp-%s-" % fixture.name) as tmp:
        work = Path(tmp)
        shutil.copy(fixture / "input.md", work / "input.md")
        if agent == "codex":
            cmd = codex_command(work, checks, model, use_skill)
        else:
            cmd = [
                "claude", "-p", prompt_for(checks),
                "--setting-sources", "",
                "--model", model,
                "--allowedTools", TOOLS,
                "--output-format", "stream-json", "--verbose",
            ]
            if use_skill:
                cmd += ["--plugin-dir", str(ROOT), "--add-dir", str(ROOT / "skills")]
        try:
            proc = run_cli(cmd, work, timeout)
        except subprocess.TimeoutExpired:
            return {"fixture": fixture.name, "error": "timed out after %ds" % timeout}
        except OSError as e:
            return {"fixture": fixture.name, "error": "could not start %s: %s" % (agent, e)}
        trace = {
            "fixture": fixture.name, "skill_used": False, "script_used": False, "cost_usd": None, "turns": None,
            "exit_code": proc.returncode, "is_error": None, "tools": [],
        }
        note = ""
        for line in proc.stdout.splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            # An event of an unknown shape must not lose the output.
            try:
                if agent == "codex":
                    note = codex_event(ev, trace) or note
                else:
                    note = claude_event(ev, trace, note)
            except (AttributeError, TypeError):
                continue
        # A run that fails after it writes output.md must not pass on that file.
        errors = []
        detail = ": " + proc.stderr.strip()[-300:] if proc.stderr.strip() else ""
        if proc.returncode != 0:
            errors.append("%s exited with status %d%s" % (agent, proc.returncode, detail))
        if trace["is_error"] is None:
            errors.append("no result event in the output")
        elif trace["is_error"]:
            errors.append("the run ended in an error: %s" % (note.strip()[:200] or "no detail"))
        output = work / "output.md"
        if output.is_file():
            shutil.copy(output, out_dir / (fixture.name + ".md"))
        else:
            errors.append("no output.md written" + ("" if proc.returncode != 0 else detail))
        if errors:
            trace["error"] = "; ".join(errors)
        (out_dir / (fixture.name + ".note.md")).write_text(note, encoding="utf-8")
        return trace


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("fixtures", nargs="*", help="fixture names (default: all)")
    ap.add_argument("--agent", choices=("claude", "codex"), default="claude")
    ap.add_argument("--model")
    ap.add_argument("--out", help="output folder (default: evals/out/<model>[-no-skill])")
    ap.add_argument("--no-skill", action="store_true", help="baseline: run without the plugin")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--judge-model", default="claude-opus-5-5", help="model that lists invented claims")
    ap.add_argument("--no-judge", action="store_true", help="skip the invented-claims judge")
    ap.add_argument("--repeat", type=int, default=1, help="number of trials per fixture")
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error("--repeat must be positive")

    if args.agent == "codex" and not args.model:
        ap.error("--agent codex requires --model")
    args.model = args.model or "claude-sonnet-5-5"
    if not shutil.which(args.agent):
        ap.error("the %s CLI is not on PATH" % args.agent)
    if not args.no_judge and not shutil.which("claude"):
        ap.error("the claude CLI is not on PATH")
    fixtures = sorted(p for p in FIXTURES.iterdir() if (p / "checks.json").exists())
    if args.fixtures:
        unknown = set(args.fixtures) - {f.name for f in fixtures}
        if unknown:
            ap.error("unknown fixtures: %s" % ", ".join(sorted(unknown)))
        fixtures = [f for f in fixtures if f.name in args.fixtures]
    # Find a broken checks.json now, not after every model run has finished.
    for f in fixtures:
        try:
            check.load(f)
        except (ValueError, OSError) as e:
            ap.error("bad fixture: %s" % e)
    label = re.sub(r"[^a-zA-Z0-9._-]", "_", args.model).lstrip(".") or "model"
    label += ("-no-skill" if args.no_skill else "")
    out_dir = Path(args.out) if args.out else ROOT / "evals" / "out" / label
    if args.repeat == 1:
        return run_batch(args, fixtures, out_dir, {})

    counts = {f.name: 0 for f in fixtures}
    status = 0
    for trial in range(1, args.repeat + 1):
        results = {}
        status |= run_batch(args, fixtures, out_dir / ("trial-%d" % trial), results)
        for name, passed in results.items():
            counts[name] += passed
    print("\nPass rates:")
    for name, passed in counts.items():
        print("  %-22s %d/%d (%.1f%%)" % (name, passed, args.repeat, 100 * passed / args.repeat))
    return status


def attempt(func, failed):
    """func, but an exception for one fixture becomes failed(message), so it
    cannot discard the paid model runs of the others."""
    def call(fixture):
        try:
            return func(fixture)
        except Exception as e:
            return failed(fixture, "%s: %s" % (type(e).__name__, e))
    return call


def run_pool(jobs, func, fixtures):
    """func for each fixture in parallel. Ctrl-C stops the CLIs that are running."""
    with cf.ThreadPoolExecutor(max_workers=jobs) as pool:
        try:
            return list(pool.map(func, fixtures))
        except KeyboardInterrupt:
            STOP.set()
            pool.shutdown()
            STOP.clear()
            raise


def run_batch(args, fixtures, out_dir, results):
    out_dir.mkdir(parents=True, exist_ok=True)
    # Keep the traces of fixtures that this batch does not run, and mark the
    # others as stopped until it ends, so that check.py --all cannot pass the
    # output of a run that failed.
    path, names = out_dir / "traces.json", {f.name for f in fixtures}
    about = {"agent": args.agent, "model": args.model, "skill_enabled": not args.no_skill}
    try:
        kept = [t for t in json.loads(path.read_text(encoding="utf-8")) if t["fixture"] not in names]
    except (OSError, ValueError, TypeError, KeyError):
        kept = []
    stopped = [{"fixture": name, "error": "the batch was stopped", **about} for name in sorted(names)]
    path.write_text(json.dumps(kept + stopped, indent=2), encoding="utf-8")

    print("Model %s, skill %s, %d fixtures -> %s\n" % (args.model, "off" if args.no_skill else "on", len(fixtures), out_dir))
    traces = run_pool(args.jobs, attempt(
        lambda f: run_one(f, out_dir, args.model, not args.no_skill, args.timeout, args.agent),
        lambda f, error: {"fixture": f.name, "error": error}), fixtures)
    for trace in traces:
        trace.update(about)
    if not args.no_judge:
        verdicts = run_pool(args.jobs, attempt(
            lambda f: judge(f, out_dir, args.judge_model, args.timeout), lambda f, error: (None, error)), fixtures)
        for t, (claims, error) in zip(traces, verdicts):
            if claims is not None:
                t["judge_claims"] = len(claims)
            if error:
                t["judge_error"] = error
    path.write_text(json.dumps(kept + traces, indent=2), encoding="utf-8")
    observed = sum(bool(t.get("skill_used")) for t in traces)
    print("Observed skill use: %d/%d attempts" % (observed, len(traces)))
    for t in traces:
        bits = ["skill" if t.get("skill_used") else "no skill", "script" if t.get("script_used") else "no script"]
        if t.get("cost_usd") is not None:
            bits.append("$%.3f" % t["cost_usd"])
        if t.get("error"):
            bits.append("ERROR: " + t["error"])
        print("  %-22s %s" % (t["fixture"], ", ".join(bits)))
    print()
    # Without --no-judge, a fixture the judge should have read but did not fails.
    status = check.run_all(
        out_dir, [f.name for f in fixtures], require_claims=not args.no_judge,
        results=results,
        run_errors={t["fixture"]: t["error"] for t in traces if t.get("error")},
        judge_errors={t["fixture"]: t["judge_error"] for t in traces if t.get("judge_error")},
    )
    errors = [t["fixture"] for t in traces if t.get("error") or t.get("judge_error")]
    if errors:
        print("Run errors in: %s" % ", ".join(errors))
    return 1 if status or errors else 0


if __name__ == "__main__":
    sys.exit(main())
