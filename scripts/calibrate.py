#!/usr/bin/env python3
"""Measure how often the scan fires on human prose written before 2022.

Downloads public-domain books from Project Gutenberg (once, into a cache
folder), cuts them into chunks of about 400 words, scans each chunk, and
prints pattern hits per 1,000 words, clusters, whole-text notes, and the
percentiles that set the thresholds in bluepencil.py.

Run it after any change to a rule or threshold. A rule that starts firing
on this corpus fires on ordinary human writing too.

    python3 scripts/calibrate.py
    python3 scripts/calibrate.py --cache /tmp/bp-corpus --show 5
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import sys
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "blue-pencil" / "scripts"))
import bluepencil as bp  # noqa: E402

BOOKS = {
    37134: "Strunk, The Elements of Style",
    205: "Thoreau, Walden",
    1080: "Swift, A Modest Proposal",
    3176: "Twain, The Innocents Abroad",
}
URL = "https://www.gutenberg.org/cache/epub/{id}/pg{id}.txt"
CHUNK_WORDS = 400
MAX_JOBS = 8


def fetch(book_id: int, cache: Path) -> str:
    path = cache / ("pg%d.txt" % book_id)
    cached = path.exists()
    if cached:
        data = path.read_bytes()
    else:
        req = urllib.request.Request(URL.format(id=book_id), headers={"User-Agent": "blue-pencil-calibrate"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
    # An error page or a partial download would skew the thresholds unseen.
    if not 0 <= data.find(b"*** START") < data.find(b"*** END"):
        sys.exit("%s is not a whole Gutenberg book: no *** START and *** END markers.%s" % (
            path if cached else req.full_url, " Delete it to download it again." if cached else ""))
    if not cached:
        cache.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    text = path.read_text(encoding="utf-8", errors="replace")
    return text[text.find("\n", text.find("*** START")) + 1 : text.find("*** END")]


def chunks(text: str):
    paras = [p.replace("\n", " ").strip() for p in re.split(r"\n\s*\n", text) if len(p.split()) > 40]
    buf = []
    for p in paras:
        buf.append(p)
        if sum(len(x.split()) for x in buf) >= CHUNK_WORDS:
            yield "\n\n".join(buf)
            buf = []


def pct(values: list, q: float) -> float:
    values = sorted(values)
    return values[int(q * (len(values) - 1))] if values else 0.0


def scans(texts: list[str], jobs: int):
    # Avoid process startup for tiny samples. map preserves example and tie order.
    if jobs == 1 or len(texts) <= 2:
        yield from map(bp.scan, texts)
        return
    with ProcessPoolExecutor(max_workers=min(jobs, len(texts))) as pool:
        yield from pool.map(bp.scan, texts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cache", default=str(Path.home() / ".cache" / "blue-pencil"), help="where to keep the downloaded books")
    ap.add_argument("--show", type=int, default=3, help="example hits to print per pattern")
    ap.add_argument("--jobs", type=int, choices=range(1, MAX_JOBS + 1),
                    default=min(MAX_JOBS, os.cpu_count() or 1),
                    help="scan processes (default: up to 8 CPUs, 1 for serial)")
    args = ap.parse_args()

    hits = collections.Counter()
    examples = collections.defaultdict(list)
    notes = collections.Counter()
    cv, dashes, tricolons = [], [], []
    n_chunks = words = cluster_chunks = 0
    corpus = [(title, chunk) for book_id, title in BOOKS.items()
              for chunk in chunks(fetch(book_id, Path(args.cache)))]
    results = scans([chunk for _, chunk in corpus], args.jobs)
    for res, (title, _) in zip(results, corpus):
        m = res["metrics"]
        n_chunks += 1
        words += m["words"]
        cluster_chunks += bool(res["clusters"])
        for f in res["artefacts"] + res["patterns"]:
            hits[f["id"]] += 1
            if len(examples[f["id"]]) < args.show:
                examples[f["id"]].append("%s: %s" % (title.split(",")[0], f["text"]))
        for note in res["notes"]:
            notes[note.split(":")[0]] += 1
        if m["sentence_cv"] is not None:
            cv.append(m["sentence_cv"])
        dashes.append(m["em_dashes_per_1000"])
        tricolons.append(1000 * m["tricolons"] / max(m["words"], 1))

    print("Corpus: %d chunks, %d words, from %s" % (n_chunks, words, "; ".join(BOOKS.values())))
    print("Pattern hits: %.2f per 1,000 words. Chunks with a cluster: %d (%.1f%%)" % (1000 * sum(hits.values()) / max(words, 1), cluster_chunks, 100 * cluster_chunks / max(n_chunks, 1)))
    print()
    for rule_id, count in hits.most_common():
        print("  %-4s %4d   %s" % (rule_id, count, " | ".join(examples[rule_id])))
    print()
    print("Whole-text notes (chunks):")
    for note, count in notes.most_common():
        print("  %-28s %4d (%.1f%%)" % (note, count, 100 * count / max(n_chunks, 1)))
    print()
    print("Sentence CV   p1 %.2f  p5 %.2f  p50 %.2f   (note below %.2f)" % (pct(cv, 0.01), pct(cv, 0.05), pct(cv, 0.5), bp.SENTENCE_CV_NOTE))
    print("Dashes/1k     p50 %.1f  p90 %.1f  p95 %.1f   (note at %d)" % (pct(dashes, 0.5), pct(dashes, 0.9), pct(dashes, 0.95), bp.DASH_NOTE_PER_1000))
    print("Tricolons/1k  p50 %.1f  p95 %.1f  p99 %.1f   (note at %d)" % (pct(tricolons, 0.5), pct(tricolons, 0.95), pct(tricolons, 0.99), bp.TRICOLON_NOTE_PER_1000))
    return 0


if __name__ == "__main__":
    sys.exit(main())
