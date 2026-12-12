"""Prepare one anonymous A/B ballot from two single-trial directories."""

import argparse
import json
import os
import secrets
from pathlib import Path

import check


def candidates(folder, enabled):
    traces = json.loads((folder / "traces.json").read_text(encoding="utf-8"))
    if not isinstance(traces, list):
        raise ValueError("expected a list of traces")
    outputs = {}
    seen = set()
    identity = None
    for trace in traces:
        if not isinstance(trace, dict) or trace.get("skill_enabled") is not enabled:
            raise ValueError("missing or unexpected skill setting for %s" % folder)
        pair = (trace.get("agent"), trace.get("model"))
        if not all(isinstance(v, str) and v for v in pair) or identity not in (None, pair):
            raise ValueError("missing or inconsistent agent or model for %s" % folder)
        identity = pair
        name = trace.get("fixture")
        if not isinstance(name, str) or name in ("", ".", "..") or Path(name).name != name or name in seen:
            raise ValueError("invalid or duplicate fixture %r" % name)
        seen.add(name)
        source, checks = check.load(check.FIXTURES / name)
        # Review IDs and the report's required source marker can reveal the group.
        if checks["mode"] == "review" or name == "churn-report":
            continue
        if trace.get("error"):
            raise ValueError("failed run for %s" % name)
        edit = (folder / (name + ".md")).read_text(encoding="utf-8").strip()
        if not edit:
            raise ValueError("empty output for %s" % name)
        outputs[name] = (source.strip(), checks["brief"], edit)
    return identity, outputs


def prepare(with_skill, baseline, dest):
    if with_skill.samefile(baseline):
        raise ValueError("choose two different runs")
    identity, edits = candidates(with_skill, True)
    other, controls = candidates(baseline, False)
    if not edits or edits.keys() != controls.keys() or identity != other:
        raise ValueError("both runs need the same agent, model and non-empty set of edits")
    key = {}
    ballot = ["Choose the edit that best meets the brief, preserves meaning and sounds like the writer.",
              "Record A, B or tie for each case. Note any factual change before you choose."]
    for name in sorted(edits):
        source, brief, a = edits[name]
        b = controls[name][2]
        if a == b:
            key[name] = "identical"
            continue
        key[name] = "B" if secrets.randbelow(2) else "A"
        if key[name] == "B":
            a, b = b, a
        ballot.extend(["=== %s ===" % name, brief, "SOURCE", source, "A", a, "B", b,
                       "Choice: ____    Reason: ____"])
    dest.mkdir(parents=True, exist_ok=False)
    private = dest / "private"
    private.mkdir(mode=0o700)
    path = private / "skill-key.json"
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(key, f, indent=2)
        f.write("\n")
    if all(value == "identical" for value in key.values()):
        print("All edits identical. No ballot needed.")
    else:
        reader = dest / "reader"
        reader.mkdir()
        (reader / "ballot.txt").write_text("\n\n".join(ballot) + "\n", encoding="utf-8")
        print("Share only", reader / "ballot.txt")
    print("Private key:", path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("with_skill", "baseline", "dest"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    try:
        prepare(args.with_skill, args.baseline, args.dest)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
