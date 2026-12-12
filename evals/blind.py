"""Prepare one anonymous A/B ballot from two single-trial directories."""

import argparse
import json
import secrets
from pathlib import Path

import check


def candidates(folder, enabled):
    traces = json.loads((folder / "traces.json").read_text(encoding="utf-8"))
    outputs = {}
    for trace in traces:
        if trace.get("skill_enabled", enabled) is not enabled:
            raise ValueError("unexpected skill setting for %s" % folder)
        name = trace["fixture"]
        if not name or Path(name).name != name or name in outputs or trace.get("error"):
            raise ValueError("invalid, duplicate or failed run for %r" % name)
        outputs[name] = (folder / (name + ".md")).read_text(encoding="utf-8").strip()
        if not outputs[name]:
            raise ValueError("empty output for %s" % name)
    return outputs


def prepare(with_skill, baseline, dest):
    if with_skill.samefile(baseline):
        raise ValueError("choose two different runs")
    edits, controls = candidates(with_skill, True), candidates(baseline, False)
    if not edits or edits.keys() != controls.keys():
        raise ValueError("both runs need the same non-empty set of fixtures")
    key = {}
    ballot = ["Choose the edit that best meets the brief, preserves meaning and sounds like the writer.",
              "Record A, B or tie for each case. Note any factual change before you choose."]
    for name in sorted(edits):
        source, checks = check.load(check.FIXTURES / name)
        if checks["mode"] == "review":
            continue
        a, b = edits[name], controls[name]
        key[name] = "B" if secrets.randbelow(2) else "A"
        if key[name] == "B":
            a, b = b, a
        ballot.extend(["=== %s ===" % name, checks["brief"], "SOURCE", source.strip(),
                       "A", a, "B", b, "Choice: ____    Reason: ____"])
    if not key:
        raise ValueError("no edits to compare")
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "ballot.txt").write_text("\n\n".join(ballot) + "\n", encoding="utf-8")
    (dest / "skill-key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("with_skill", "baseline", "dest"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    try:
        prepare(args.with_skill, args.baseline, args.dest)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
