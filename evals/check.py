#!/usr/bin/env python3
"""Check a rewrite against its fixture. Standard library only.

    python3 evals/check.py evals/fixtures/launch-email out/launch-email.md
    python3 evals/check.py --all out/            # every fixture, out/<name>.md
    python3 evals/check.py --all evals/examples  # self-test on the reference rewrites

A run directory may also hold <name>.note.md, the reply the model gave
outside the deliverable (its change note), and <name>.claims.json, the
judge's list of claims the source does not support. A non-empty list fails.

Exit status is 1 if any fixture fails.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "evals" / "fixtures"
sys.path.insert(0, str(ROOT / "skills" / "blue-pencil" / "scripts"))
import bluepencil as bp  # noqa: E402

KNOWN_KEYS = {
    "brief", "mode", "genre", "expected", "required", "required_regex", "banned", "banned_regex",
    "banned_ids", "max_clusters", "no_new_facts", "allow_new", "max_words_ratio", "min_words_ratio",
    "max_words", "max_drift_flags", "min_similarity", "starts_with_regex", "first_line_max",
    "review_ids", "review_ids_min", "note_regex",
}


def norm(text: str) -> str:
    return bp._norm_quotes(text).strip()


def load(fixture: Path) -> tuple:
    checks = json.loads((fixture / "checks.json").read_text(encoding="utf-8"))
    unknown = set(checks) - KNOWN_KEYS
    if unknown:
        raise ValueError("%s: unknown check keys %s" % (fixture.name, sorted(unknown)))
    return (fixture / "input.md").read_text(encoding="utf-8"), checks


def check(fixture: Path, output: str, note: str | None = None, claims: list | None = None) -> list:
    """Return a list of failure messages. Empty means the output passes."""
    source, c = load(fixture)
    out = norm(output)
    low = out.lower()
    fails = []

    if "expected" in c and out != norm(c["expected"]):
        fails.append("expected exactly %r, got %r" % (c["expected"], out[:200]))
    for s in c.get("required", []):
        if norm(s).lower() not in low:
            fails.append("missing required %r" % s)
    for rx in c.get("required_regex", []):
        if not re.search(rx, out):
            fails.append("missing required pattern /%s/" % rx)
    for s in c.get("banned", []):
        if norm(s).lower() in low:
            fails.append("contains banned %r" % s)
    for rx in c.get("banned_regex", []):
        m = re.search(rx, out)
        if m:
            fails.append("contains banned pattern /%s/: %r" % (rx, m.group(0)[:60]))
    if "starts_with_regex" in c and not re.search(c["starts_with_regex"], out):
        fails.append("does not open with /%s/: %r" % (c["starts_with_regex"], out[:60]))
    if "first_line_max" in c:
        first = out.split("\n", 1)[0]
        if len(first) > c["first_line_max"]:
            fails.append("first line is %d characters (max %d)" % (len(first), c["first_line_max"]))

    if c.get("mode") == "review":
        ids = {i for i in c.get("review_ids", []) if re.search(r"\b%s\b" % re.escape(i), output)}
        need = c.get("review_ids_min", 1)
        if len(ids) < need:
            fails.append("review cites %d of the expected pattern IDs (need %d): %s" % (len(ids), need, sorted(ids)))
    else:
        scan = bp.scan(output)
        found = {f["id"] for f in scan["artefacts"] + scan["patterns"]}
        for rule_id in c.get("banned_ids", []):
            if rule_id in found:
                hits = [f["text"] for f in scan["artefacts"] + scan["patterns"] if f["id"] == rule_id]
                fails.append("scan still finds %s: %s" % (rule_id, hits[:3]))
        if "max_clusters" in c and len(scan["clusters"]) > c["max_clusters"]:
            fails.append("scan finds %d cluster(s): %s" % (len(scan["clusters"]), [cl["ids"] for cl in scan["clusters"]]))

        words_in = bp.style_metrics(bp.prepare(source).prose)["words"] or 1
        words_out = bp.style_metrics(bp.prepare(output).prose)["words"]
        ratio = words_out / words_in
        if "max_words_ratio" in c and ratio > c["max_words_ratio"]:
            fails.append("word ratio %.2f is above %.2f" % (ratio, c["max_words_ratio"]))
        if "min_words_ratio" in c and ratio < c["min_words_ratio"]:
            fails.append("word ratio %.2f is below %.2f" % (ratio, c["min_words_ratio"]))
        if "max_words" in c and words_out > c["max_words"]:
            fails.append("%d words (max %d)" % (words_out, c["max_words"]))

        if c.get("no_new_facts") or "max_drift_flags" in c:
            # The brief is part of the source: a name or date it gives is not invented.
            cmp = bp.compare(source, output, context=c.get("brief", ""))
            if c.get("no_new_facts"):
                allow = {a.lower() for a in c.get("allow_new", [])}
                added = {k: [x for x in v if x.lower() not in allow] for k, v in cmp["added"].items()}
                added = {k: v for k, v in added.items() if v}
                if added:
                    fails.append("new facts not in the source: %s" % added)
            if "max_drift_flags" in c:
                flags = [d["metric"] for d in cmp["drift"] if d["flag"]]
                if len(flags) > c["max_drift_flags"]:
                    fails.append("voice drift on %s" % flags)
        if "min_similarity" in c:
            sim = difflib.SequenceMatcher(None, norm(source).split(), out.split()).ratio()
            if sim < c["min_similarity"]:
                fails.append("similarity to the source %.2f is below %.2f (too much rewritten)" % (sim, c["min_similarity"]))

    if claims:
        fails.append("invented or changed claims (judge): %s" % claims)
    if "note_regex" in c:
        if note is None:
            fails.append("no change note found to check /%s/" % c["note_regex"])
        elif not re.search(c["note_regex"], note):
            fails.append("change note does not match /%s/" % c["note_regex"])
    return fails


def run_all(out_dir: Path, names: list | None = None) -> int:
    fixtures = sorted(p for p in FIXTURES.iterdir() if (p / "checks.json").exists())
    if names:
        fixtures = [f for f in fixtures if f.name in names]
    failed = 0
    for fx in fixtures:
        out_path = out_dir / (fx.name + ".md")
        if not out_path.exists():
            print("SKIP %-22s no output at %s" % (fx.name, out_path))
            continue
        note_path = out_dir / (fx.name + ".note.md")
        note = note_path.read_text(encoding="utf-8") if note_path.exists() else None
        claims_path = out_dir / (fx.name + ".claims.json")
        claims = json.loads(claims_path.read_text(encoding="utf-8")) if claims_path.exists() else None
        fails = check(fx, out_path.read_text(encoding="utf-8"), note, claims)
        print("%s %s" % ("PASS" if not fails else "FAIL", fx.name))
        for f in fails:
            print("     - " + f)
        failed += bool(fails)
    print("\n%d of %d fixtures passed" % (len(fixtures) - failed, len(fixtures)))
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="*", help="FIXTURE_DIR OUTPUT_FILE")
    ap.add_argument("--all", metavar="OUT_DIR", help="check OUT_DIR/<fixture>.md for every fixture")
    ap.add_argument("--note", help="change note file for a single check")
    args = ap.parse_args()
    if args.all:
        return run_all(Path(args.all), args.paths or None)
    if len(args.paths) != 2:
        ap.error("give FIXTURE_DIR OUTPUT_FILE, or --all OUT_DIR")
    note = Path(args.note).read_text(encoding="utf-8") if args.note else None
    fails = check(Path(args.paths[0]), Path(args.paths[1]).read_text(encoding="utf-8"), note)
    for f in fails:
        print("- " + f)
    print("PASS" if not fails else "FAIL")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
