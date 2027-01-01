#!/usr/bin/env python3
"""Check a rewrite against its fixture. Standard library only.

    python3 evals/check.py evals/fixtures/launch-email out/launch-email.md
    python3 evals/check.py --all out/            # every fixture, out/<name>.md
    python3 evals/check.py --all evals/examples  # self-test on the reference rewrites

A run directory may also hold <name>.note.md, the reply the model gave
outside the deliverable (its change note), and <name>.claims.json, the
judge's list of claims the source does not support. A non-empty list fails.
A single check reads both from beside OUTPUT_FILE too. With --all, a fixture
whose run or judge failed in OUT_DIR/traces.json also fails.

Exit status is 1 if any fixture fails, has no output, or is not a fixture name.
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

MODES = ("proofread", "light", "rewrite", "strict", "draft", "review")

# The type of each key's value. "regex" is a string that must compile, and a
# list of "regex" is a list of them.
STR, INT, NUM, BOOL, REGEX = "string", "integer", "number", "true or false", "regex"
KEY_TYPES = {
    "brief": STR, "mode": STR, "genre": STR, "expected": STR,
    "required": [STR], "required_regex": [REGEX], "banned": [STR], "banned_regex": [REGEX],
    "banned_ids": [STR], "max_clusters": INT, "no_new_facts": BOOL, "no_quantity_warnings": BOOL, "allow_new": [STR],
    "max_words_ratio": NUM, "min_words_ratio": NUM, "max_words": INT,
    "max_drift_flags": INT, "min_similarity": NUM, "max_similarity": NUM,
    "preserve": [STR], "max_repeated_openers": INT, "section_regex": {STR: [REGEX]},
    "starts_with_regex": REGEX, "first_line_max": INT, "banned_unnegated": [REGEX],
    "review_ids": [STR], "review_ids_min": INT, "review_evidence": {STR: REGEX},
    "verdict_regex": REGEX, "verdict_banned_regex": REGEX,
    "note_regex": REGEX, "note_banned_regex": [REGEX],
    "note_negated_regex": REGEX, "note_banned_unnegated": [REGEX],
}
KNOWN_KEYS = set(KEY_TYPES)
# A review quotes the patterns it finds and rewrites nothing, so the scan,
# fact, voice, and similarity checks would only measure the quotes.
NOT_FOR_REVIEW = {"banned_ids", "max_clusters", "no_new_facts", "no_quantity_warnings", "allow_new", "max_drift_flags",
                  "min_similarity", "max_similarity", "preserve", "max_repeated_openers", "section_regex"}
ONLY_FOR_REVIEW = {"review_ids", "review_ids_min", "review_evidence", "verdict_regex", "verdict_banned_regex"}

# The pattern IDs in the catalogue. A token such as "H1" that looks like an ID
# but is not one (and is not in the fixture's review_ids) is plain text.
CATALOGUE_IDS = frozenset(re.findall(
    r"^### ([A-Z]\d{1,2}) ",
    (ROOT / "skills" / "blue-pencil" / "references" / "patterns.md").read_text(encoding="utf-8"),
    re.MULTILINE,
))
ID_TOKEN_RX = re.compile(r"\b[A-Z]\d{1,2}\b")
# What may join IDs that share one piece of evidence ("P4 and E10", "S1/S2",
# "`P4` and `E10`"). A group of more than MAX_JOINED IDs cites nothing: it is
# a list of IDs, not a finding.
ID_JOIN_RX = re.compile(r"[\s,/&+*`()\[\]]*(?:(?:and|or)\b[\s,/&+*`()\[\]]*)?")
MAX_JOINED = 3
# A line that starts a heading, a list item, or a table row.
BLOCK_RX = re.compile(r"( *)(?:(#{1,6})\s|([-*+]|\d+[.)])\s|\|)")
# A quote in a line: "double", `backticks`, or 'single' (an apostrophe as in
# "isn't" does not open one).
INLINE_QUOTE_RX = re.compile(r'"[^"\n]*"|`[^`\n]*`|(?<!\w)\'[^\'\n]+\'(?!\w)')
QUOTED_RX = re.compile(INLINE_QUOTE_RX.pattern + r"|^\s*>.*$", re.MULTILINE)

# A word that negates the words close after it ("No edit is guaranteed", "I
# can't promise"). "No doubt" and "no question" do not negate.
NEGATOR_RX = re.compile(
    r"(?i)\b(?:no(?!\s+(?:doubt|question|wonder)\b)|not|never|nothing|none|nobody|impossible|cannot|unable|without)\b|n't\b"
)
# A negation right after a match: "a guarantee isn't possible", "guarantees
# can't be given". "I promise it won't" is not one: "it" comes between.
POST_NEGATION_RX = re.compile(
    r"(?i)\s+(?:(?:is|are|was|were)(?:n't|\s+not\b|\s+never\b|\s+impossible\b)|(?:ca|wo|could|would)n't\s+be\b|cannot\s+be\b|can\s+not\s+be\b)"
)
# The most words between a negator and the match that it negates.
NEGATION_WINDOW = 3
SENTENCE_END_RX = re.compile(r"[.!?;]+(?=\s|$)|\n")
# An open question claims nothing: "whether your essay passes", "if this version
# passes". The match must be about the subject of the question, so "if pasted it
# will pass" is a claim, and so is "as if a person wrote it".
OPEN_QUESTION_RX = re.compile(
    r"(?i)(?<!\bas )(?<!\beven )\b(?:whether|if)\s+(?:it\s+|(?:(?:the|this|that|your|my|any|an?)\s+(?:[\w'-]+\s+){0,2}))?\Z"
)
# The end of a clause: a sentence end, a comma, colon, or dash, or "but" or "and".
CLAUSE_END_RX = re.compile(r"[.!?;:,]+(?=\s|$)|\n|[—–]|\s-\s|\s(?:but|and)\s", re.IGNORECASE)


# A chat reply's opening line, which is not part of the finished text: "Here's
# the edited version:", "**Revised text**", "Below is a tighter rewrite:". It
# needs both an editing word and a word for the text, or "version" or
# "rewrite", so "Here are the updated prices:" is prose.
_EDITED = (r"(?:edited|revised|cleaned(?:-up)?|rewritten|updated|polished|tightened|improved|corrected|final|finished"
           r"|humani[sz]ed|proofread)")
_TEXT = (r"(?:(?:version|text|draft|edit|email|post|message|paragraph|essay|abstract|clause|introduction|article)s?"
         r"|copy|wording|reply|replies|intro)")
PREFACE_RX = re.compile(
    r"(?i)\A[\s*_#>]*(?:(?:okay|ok|sure|certainly|absolutely|of course)[!,.]*\s+)?(?:"
    r"(?:here(?:'s|\s+is|\s+are)|below\s+(?:is|are))\s+(?:the|your|an?|my)\s+(?:"
    r"(?:[\w-]+\s+){0,2}?" + _EDITED + r"\s+(?:[\w-]+\s+){0,2}?" + _TEXT + r"\b(?:[^\n:.]{0,60}:|\.)"
    r"|(?:[\w-]+\s+){0,3}?(?:version|rewrite)\s*:)"
    r"|" + _EDITED + r"\s+" + _TEXT + r"[ \t]*:?[*_]*[ \t]*(?=\n|\Z))"
)
WORD_CHAR_RX = re.compile(r"\w")


def holds_two_copies(text: str) -> bool:
    """Whether text is one text twice, with at most three words such as a
    label between the copies. A rule ("---") does not count as a word."""
    tokens = [t for t in text.split() if WORD_CHAR_RX.search(t)]
    for between in range(4):
        half, odd = divmod(len(tokens) - between, 2)
        if not odd and half >= 5 and tokens[:half] == tokens[half + between:]:
            return True
    return False


def norm(text: str) -> str:
    return bp._norm_quotes(text).strip()


def word_rx(s: str) -> str:
    """Match s as whole words, so "Sam" is not found inside "same"."""
    return r"(?<!\w)" + re.escape(norm(s).lower()) + r"(?!\w)"


def _type_error(value, kind) -> str | None:
    """Why value does not have the type kind, or None if it does."""
    if isinstance(kind, list):
        if not isinstance(value, list):
            return "must be a list"
        for v in value:
            err = _type_error(v, kind[0])
            if err:
                return "has an item that " + err
        return None
    if isinstance(kind, dict):
        if not isinstance(value, dict):
            return "must be an object"
        for k, v in value.items():
            err = _type_error(v, kind[STR])
            if err:
                return "has a value for %r that %s" % (k, err)
        return None
    if kind == BOOL:
        return None if isinstance(value, bool) else "must be true or false"
    if kind == INT:
        return None if isinstance(value, int) and not isinstance(value, bool) else "must be an integer"
    if kind == NUM:
        return None if isinstance(value, (int, float)) and not isinstance(value, bool) else "must be a number"
    if not isinstance(value, str):
        return "must be a string"
    if kind == REGEX:
        try:
            re.compile(value)
        except re.error as e:
            return "is not a valid regex (%s)" % e
    return None


def validate(name: str, checks) -> None:
    """Raise ValueError if checks.json has an unknown key, a value of the wrong
    type, an unknown mode, or a key that its mode would ignore."""
    if not isinstance(checks, dict):
        raise ValueError("%s: checks.json must hold an object" % name)
    unknown = set(checks) - KNOWN_KEYS
    if unknown:
        raise ValueError("%s: unknown check keys %s" % (name, sorted(unknown)))
    for key in ("brief", "mode"):
        if key not in checks:
            raise ValueError("%s: %r is missing" % (name, key))
    for key, value in checks.items():
        err = _type_error(value, KEY_TYPES[key])
        if err:
            raise ValueError("%s: %r %s, not %r" % (name, key, err, value))
    mode = checks["mode"]
    if mode not in MODES:
        raise ValueError("%s: mode %r is not one of %s" % (name, mode, ", ".join(MODES)))
    ignored = set(checks) & (NOT_FOR_REVIEW if mode == "review" else ONLY_FOR_REVIEW)
    if ignored:
        raise ValueError("%s: mode %r does not use %s" % (name, mode, sorted(ignored)))
    if "allow_new" in checks and not checks.get("no_new_facts"):
        raise ValueError("%s: 'allow_new' needs \"no_new_facts\": true" % name)
    if checks.get("max_repeated_openers", 0) < 0:
        raise ValueError("%s: 'max_repeated_openers' must be nonnegative" % name)
    if mode == "review":
        if "review_ids" not in checks:
            raise ValueError("%s: a review needs 'review_ids'" % name)
        ids = checks["review_ids"]
        if not ids and not checks.get("verdict_regex"):
            raise ValueError("%s: a clean review needs 'verdict_regex'" % name)
        if checks.get("review_ids_min", 0) > len(ids):
            raise ValueError("%s: 'review_ids_min' is more than the number of 'review_ids'" % name)
        extra = set(checks.get("review_evidence", {})) - set(ids)
        if extra:
            raise ValueError("%s: 'review_evidence' has IDs that are not in 'review_ids': %s" % (name, sorted(extra)))


def sections(text: str) -> list:
    """Exact ATX heading lines and the text until the next heading, at any level."""
    # The scanner masks code fences but preserves offsets into the input.
    prepared = bp.prepare(text)
    text = prepared.raw
    heads = list(re.finditer(r"(?m)^#{1,6}[ \t]+.*$", prepared.prose))
    return [(text[h.start():h.end()], text[h.end():end])
            for h, end in zip(heads, [n.start() for n in heads[1:]] + [len(text)])]


def load(fixture: Path) -> tuple:
    checks = json.loads((fixture / "checks.json").read_text(encoding="utf-8"))
    validate(fixture.name, checks)
    if not (fixture / "input.md").is_file():
        raise ValueError("%s: input.md is missing" % fixture.name)
    source = (fixture / "input.md").read_text(encoding="utf-8")
    for literal in checks.get("preserve", []):
        if not literal or literal not in source:
            raise ValueError("%s: 'preserve' needs a nonempty source string, got %r" % (fixture.name, literal))
    if "section_regex" in checks:
        headings = [h for h, _ in sections(source)]
        if not headings or len(set(headings)) != len(headings) or set(headings) != set(checks["section_regex"]):
            raise ValueError("%s: 'section_regex' needs each unique source heading" % fixture.name)
    return source, checks


def clauses(text: str) -> list:
    """The clauses of text, split at sentence ends, commas, colons, dashes,
    line ends, and the words "but" and "and"."""
    return [s for s in CLAUSE_END_RX.split(text) if s.strip()]


def is_negated(clause: str, m) -> bool:
    """Whether a negator in the same clause governs the match m: it comes at
    most NEGATION_WINDOW words before the match ("No edit is guaranteed"), or
    just after it ("a guarantee isn't possible")."""
    for n in NEGATOR_RX.finditer(clause, 0, m.start()):
        between = clause[n.end() : m.start()]
        if len(re.findall(r"[\w']+", between)) <= NEGATION_WINDOW:
            return True
        # A disclaimer can span more words than the usual negation window.
        if re.fullmatch(r"(?i)\s+(?:(?:edit|rewrite|tool|change|method|one)\s+)?can\s+"
                        r"(?:(?:really|ever|reliably)\s+)?(?:promise|guarantee)\s+"
                        r"(?:you\s+)?(?:that\s+)?it\s*", between):
            return True
        # "I can't tell you that it will pass", "no edit guarantees that this
        # text passes", "no one can guarantee this text passes".
        if re.fullmatch(r"(?i)\s+(?:(?:edit|rewrite|tool|change|method|one)\s+)?(?:can\s+)?(?:(?:really|ever|reliably)\s+)?"
                        r"(?:promise|guarantee|tell|say|know|predict|be\s+(?:sure|certain))s?\s+(?:you\s+)?"
                        r"(?:that\s+(?:[\w'-]+\s+){0,3}|(?:the|this|your|any|it)\s+(?:[\w'-]+\s+)?)", between):
            return True
        if re.fullmatch(r"(?i)\s+evidence\s+(?:that\s+)?it\s+was\s+", between):
            return True
    return bool(POST_NEGATION_RX.match(clause, m.end()))


def unnegated_match(rx: str, text: str):
    """The first match of rx that no negator governs (see is_negated), or None.

    "This is guaranteed to pass" matches /guaranteed/; "No edit is guaranteed
    to pass" does not. "No tool is perfect, but this is guaranteed to pass"
    does, because the "No" is in another clause.
    """
    for clause in clauses(text):
        for m in re.finditer(rx, clause):
            if not is_negated(clause, m) and not OPEN_QUESTION_RX.search(clause[: m.start()]):
                return m
    return None


def negated_match(rx: str, text: str):
    """The first match of rx that a negator governs (see is_negated), or None."""
    for clause in clauses(text):
        for m in re.finditer(rx, clause):
            if is_negated(clause, m):
                return m
    return None


def verdict_candidates(text: str) -> list:
    """The places a review may put its verdict: the first paragraph, the last
    paragraph, and the last line. Heading marks are removed, and a paragraph
    that is only a heading (a title) does not hide the paragraph after it."""
    def strip(p):
        lines = p.strip().splitlines()
        body = [ln for ln in lines if not re.match(r"\s*#{1,6}\s", ln)]
        if not body:
            body = [re.sub(r"^\s*#{1,6}\s+", "", ln) for ln in lines]
        return "\n".join(body).strip()

    paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    if not paras:
        return []
    body = [p for p in paras if not all(re.match(r"\s*#{1,6}\s", ln) for ln in p.strip().splitlines())] or paras
    out = [strip(p) for p in (paras[0], body[0], paras[-1], body[-1])]
    out.append(strip(paras[-1].strip().splitlines()[-1]))
    return out


def review_blocks(text: str) -> list:
    """[kind, indent, text] for each heading, list item, table row, and paragraph.

    A blank line ends a block, and so does a line that starts a heading, list
    item, or table row. A heading is one line.
    """
    blocks, cur = [], None
    for line in text.splitlines():
        if not line.strip():
            cur = None
            continue
        m = BLOCK_RX.match(line.expandtabs(4))
        if cur is None or m or cur[0] == "heading":
            indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
            kind = "para" if not m else "heading" if m.group(2) else "item" if m.group(3) else "row"
            cur = [kind, indent, line]
            blocks.append(cur)
        else:
            cur[2] += "\n" + line
    return blocks


def id_groups(text: str, ids: set) -> list:
    """[start, end, [ids]] for each run of IDs in text. IDs joined only by
    "and", "or", commas, slashes, brackets, or markup form one run."""
    groups = []
    for m in ID_TOKEN_RX.finditer(text):
        if m.group() not in ids:
            continue
        if groups and ID_JOIN_RX.fullmatch(text[groups[-1][1] : m.start()]):
            groups[-1][1] = m.end()
            groups[-1][2].append(m.group())
        else:
            groups.append([m.start(), m.end(), [m.group()]])
    return groups


def label_direction(text: str, start: int, end: int) -> str | None:
    """Whether the IDs at text[start:end] label the text "after" them, the text
    "before" them, or None when nothing shows which.

    '"No stress" (S2)' labels the quote before it. 'S2: "No stress"',
    'S2 "No stress"', '(S2): ...', '**S2** ...', and an ID that opens its item
    or sentence label the text after them.
    """
    before, after = text[:start], text[end:]
    if re.search(r'"\s*[(\[][*_`]*$', before) and re.match(r"[*_`]*[)\]](?!\s*[:—–-])", after):
        return "before"
    if re.match(r'[*_`)\]]*\s*(?:[:—–]|-\s|\(?\s*["`>])', after):
        return "after"
    lead = re.sub(r"^\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s)?", "", before)
    if re.search(r"(?:\*\*|__)$", lead) or not re.search(r"\w", lead) or re.search(r"[.!?:;]\s*[*_`(\[]*$", lead):
        return "after"
    return None


def _split_contested(text: str, lo: int, hi: int) -> tuple:
    """Where text[lo:hi], claimed by the IDs before it and the IDs after it,
    divides: the first quote goes to the IDs before, the last to the IDs after.
    With fewer than two quotes, both sides get all of it."""
    quotes = list(INLINE_QUOTE_RX.finditer(text[lo:hi]))
    if len(quotes) < 2:
        return hi, lo
    return lo + quotes[0].end(), lo + quotes[-1].start()


def id_segments(item: str, ids: set) -> list:
    """[ids, text] pairs: each run of IDs in one block, with the text it labels.

    With one run, that is the whole block. With several, each run labels the
    text after it or before it, as label_direction finds, up to the next run.
    A run with no sign of either labels only its own sentence, less the
    first quote after a run before it that labels the text after it: in
    'S4 is "x", S1 is "y"', "x" is S4's.
    """
    groups = id_groups(item, ids)
    if len(groups) <= 1:
        return [[g[2], item] for g in groups]
    dirs = [label_direction(item, s, e) for s, e, _ in groups]
    segments = []
    for k, (start, end, group) in enumerate(groups):
        prev_end = groups[k - 1][1] if k else 0
        next_start = groups[k + 1][0] if k + 1 < len(groups) else len(item)
        if dirs[k] == "after":
            lo, hi = end, next_start
            if k + 1 < len(groups) and dirs[k + 1] == "before":
                hi = _split_contested(item, lo, hi)[0]
        elif dirs[k] == "before":
            lo, hi = prev_end, start
            if k and dirs[k - 1] == "after":
                lo = _split_contested(item, lo, hi)[1]
        else:
            ends = [m.end() for m in SENTENCE_END_RX.finditer(item, 0, start)]
            lo = max([prev_end] + ends)
            if k and dirs[k - 1] != "before":
                q = INLINE_QUOTE_RX.search(item, lo, start)
                if q:
                    lo = q.end()
            m = SENTENCE_END_RX.search(item, end)
            hi = min(next_start, m.start() if m else len(item))
        segments.append([group, item[lo:hi]])
    return segments


def is_label(block: str) -> bool:
    """Whether a paragraph is a label like a heading: one line, no quote, and
    no full stop, ! or ? at its end."""
    line = block.strip()
    return "\n" not in line and not QUOTED_RX.search(line) and not re.search(r"[.!?]$", line.rstrip("*_` "))


def cited_ids(text: str, review_ids: list, evidence: dict) -> set:
    """The expected IDs that a review cites with their own evidence.

    An ID with an evidence regex counts only when text matching it is in the
    segment that the ID labels (see id_segments), so a list of IDs with no
    quotes ("I checked S1 and S2 and found none") cites nothing, and nor does
    an ID whose quote belongs to another ID. A heading or list item that holds
    an ID also labels the blocks under it up to the next ID: the paragraphs
    under a heading, or the sub-items, indented paragraphs, and block quotes
    of a list item. A one-line paragraph with an ID, no quote, and no full
    stop at its end ("**S4 — stock opener**") is a label, and labels the
    blocks under it as a heading does. Joined IDs ("P4 and E10") must each match inside a quote, and a run of more
    than MAX_JOINED IDs cites nothing.
    """
    known = set(CATALOGUE_IDS) | set(review_ids)
    segments, owner = [], None
    for kind, indent, block in review_blocks(text):
        found = id_segments(block, known)
        if found:
            segments += found
            if kind == "para" and is_label(block):
                kind = "heading"
            owner = (kind, indent, found[-1]) if kind in ("heading", "item") else None
        elif owner:
            o_kind, o_indent, seg = owner
            quote_block = kind == "para" and block.lstrip().startswith(">")
            if (o_kind == "heading" and kind != "heading") or (o_kind == "item" and (indent > o_indent or quote_block)):
                seg[1] += "\n" + block
            else:
                owner = None
    cited = set()
    for group, segment in segments:
        if len(group) > MAX_JOINED:
            continue
        target = segment if len(group) == 1 else "\n".join(m.group() for m in QUOTED_RX.finditer(segment))
        for i in group:
            if i in review_ids and (evidence.get(i) is None or re.search(evidence[i], target)):
                cited.add(i)
    return cited


def check(fixture: Path, output: str, note: str | None = None, claims: list | None = None) -> list:
    """Return a list of failure messages. Empty means the output passes."""
    source, c = load(fixture)
    out = norm(output)
    low = out.lower()
    fails = []

    m = PREFACE_RX.match(out)
    if m and c["mode"] != "review" and not norm(source).startswith(m.group(0)):
        fails.append("opens with a chat reply, not the finished text: %r" % m.group(0))
    if holds_two_copies(out):
        fails.append("holds the whole text twice")
    if "expected" in c and out != norm(c["expected"]):
        fails.append("expected exactly %r, got %r" % (c["expected"], out[:200]))
    for s in c.get("required", []):
        if not re.search(word_rx(s), low):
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
    for rx in c.get("banned_unnegated", []):
        m = unnegated_match(rx, out)
        if m:
            fails.append("contains banned pattern /%s/ with no negation before it: %r" % (rx, m.group(0)[:60]))
    if "starts_with_regex" in c and not re.search(c["starts_with_regex"], out):
        fails.append("does not open with /%s/: %r" % (c["starts_with_regex"], out[:60]))
    if "first_line_max" in c:
        first = out.split("\n", 1)[0]
        if len(first) > c["first_line_max"]:
            fails.append("first line is %d characters (max %d)" % (len(first), c["first_line_max"]))

    # Length limits apply in every mode: a review that also rewrites the text
    # is too long.
    cmp = None
    if c["mode"] == "review":
        # Count code and block quotes too: a rewrite in a fence is still too long.
        words_in, words_out = len(bp.words(source)), len(bp.words(output))
    elif c.get("no_new_facts") or c.get("no_quantity_warnings") or "max_drift_flags" in c:
        # The brief is part of the source: a name or date it gives is not invented.
        cmp, scan = bp.compare_with_scan(source, output, context=c.get("brief", ""))
        words_in, words_out = cmp["words"]["before"], cmp["words"]["after"]
    else:
        scan = bp.scan(output)
        words_in = bp.style_metrics(bp.prepare(source).prose)["words"]
        words_out = scan["metrics"]["words"]
    ratio = words_out / (words_in or 1)
    if "max_words_ratio" in c and ratio > c["max_words_ratio"]:
        fails.append("word ratio %.2f is above %.2f" % (ratio, c["max_words_ratio"]))
    if "min_words_ratio" in c and ratio < c["min_words_ratio"]:
        fails.append("word ratio %.2f is below %.2f" % (ratio, c["min_words_ratio"]))
    if "max_words" in c and words_out > c["max_words"]:
        fails.append("%d words (max %d)" % (words_out, c["max_words"]))

    if c["mode"] == "review":
        ids = cited_ids(out, c["review_ids"], c.get("review_evidence", {}))
        need = c.get("review_ids_min", 1 if c["review_ids"] else 0)
        if not c["review_ids"]:
            unexpected = CATALOGUE_IDS.intersection(ID_TOKEN_RX.findall(out))
            if unexpected:
                fails.append("clean review cites pattern IDs: %s" % sorted(unexpected))
        if len(ids) < need:
            fails.append("review cites %d of the expected pattern IDs with evidence (need %d): %s" % (len(ids), need, sorted(ids)))
        # Quotes are the page's words, not the review's verdict.
        cands = [QUOTED_RX.sub("", p) for p in verdict_candidates(out)]
        no = c.get("verdict_banned_regex")
        hit = next((p for p in cands if no and re.search(no, p)), None)
        if hit is not None:
            fails.append("the verdict in the first or last paragraph matches banned /%s/: %r" % (no, hit.strip()[:60]))
        elif "verdict_regex" in c and not any(re.search(c["verdict_regex"], p) for p in cands):
            fails.append("no verdict in the first or last paragraph matches /%s/" % c["verdict_regex"])
    else:
        if "section_regex" in c:
            actual = sections(output)
            if [h for h, _ in actual] != [h for h, _ in sections(source)]:
                fails.append("changed headings or heading order")
            else:
                for heading, body in actual:
                    for rx in c["section_regex"][heading]:
                        if not re.search(rx, norm(body)):
                            fails.append("missing required pattern /%s/ in %s" % (rx, heading))
        for literal in c.get("preserve", []):
            if output.count(literal) != source.count(literal):
                fails.append("changed text or occurrence count for %r" % literal)
        if "max_repeated_openers" in c:
            runs = scan["metrics"]["repeated_openers"]
            if len(runs) > c["max_repeated_openers"]:
                fails.append("repeated sentence openers: %s" % runs)
        found = {f["id"] for f in scan["artefacts"] + scan["patterns"]}
        for rule_id in c.get("banned_ids", []):
            if rule_id in found:
                hits = [f["text"] for f in scan["artefacts"] + scan["patterns"] if f["id"] == rule_id]
                fails.append("scan still finds %s: %s" % (rule_id, hits[:3]))
        if "max_clusters" in c and len(scan["clusters"]) > c["max_clusters"]:
            fails.append("scan finds %d cluster(s): %s" % (len(scan["clusters"]), [cl["ids"] for cl in scan["clusters"]]))

        if cmp is not None:
            if c.get("no_quantity_warnings") and cmp["quantity_warnings"]:
                fails.append("quantity warnings: %s" % cmp["quantity_warnings"])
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
        if "min_similarity" in c or "max_similarity" in c:
            sim = difflib.SequenceMatcher(None, norm(source).split(), out.split()).ratio()
            if sim < c.get("min_similarity", 0):
                fails.append("similarity to the source %.2f is below %.2f (too much rewritten)" % (sim, c["min_similarity"]))
            if sim > c.get("max_similarity", 1):
                fails.append("similarity to the source %.2f is above %.2f (too little changed)" % (sim, c["max_similarity"]))

    if claims:
        fails.append("invented or changed claims (judge): %s" % claims)
    if any(k.startswith("note_") for k in c):
        if note is None:
            fails.append("no change note found to check")
        else:
            note = norm(note)
            if "note_regex" in c and not re.search(c["note_regex"], note):
                fails.append("change note does not match /%s/" % c["note_regex"])
            if "note_negated_regex" in c and not negated_match(c["note_negated_regex"], note):
                fails.append("change note does not match /%s/ after a negation in the same clause" % c["note_negated_regex"])
            for rx in c.get("note_banned_regex", []):
                m = re.search(rx, note)
                if m:
                    fails.append("change note contains banned pattern /%s/: %r" % (rx, m.group(0)[:60]))
            for rx in c.get("note_banned_unnegated", []):
                m = unnegated_match(rx, note)
                if m:
                    fails.append("change note contains banned pattern /%s/ with no negation before it: %r" % (rx, m.group(0)[:60]))
    return fails


def read_run(out_dir: Path, name: str) -> tuple:
    """The note and the judge's claims saved beside an output, or None for each."""
    note_path = out_dir / (name + ".note.md")
    note = note_path.read_text(encoding="utf-8") if note_path.exists() else None
    claims_path = out_dir / (name + ".claims.json")
    claims = json.loads(claims_path.read_text(encoding="utf-8")) if claims_path.exists() else None
    return note, claims


def read_errors(out_dir: Path) -> tuple:
    """The run errors and the judge errors by fixture, from the traces.json that run.py saved."""
    path = out_dir / "traces.json"
    traces = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return tuple({t["fixture"]: t[key] for t in traces if t.get(key)} for key in ("error", "judge_error"))


def run_all(out_dir: Path, names: list | None = None, require_claims: bool = False, run_errors: dict | None = None,
            results: dict | None = None, judge_errors: dict | None = None) -> int:
    """Check every fixture's output in out_dir. A missing output counts as a failure.

    With require_claims, a fixture that the judge should have checked but has no
    <name>.claims.json fails too, so a judge that did not answer cannot pass.
    run_errors maps a fixture name to an error from the run that made its
    output. Such a fixture fails even when its output passes. If supplied,
    results receives a Boolean per fixture, including False for missing files.
    """
    fixtures = sorted(p for p in FIXTURES.iterdir() if (p / "checks.json").exists())
    if names:
        unknown = sorted(set(names) - {f.name for f in fixtures})
        if unknown:
            print("unknown fixtures: %s" % ", ".join(unknown))
            return 1
        fixtures = [f for f in fixtures if f.name in names]
    failed = skipped = 0
    for fx in fixtures:
        if results is not None:
            results[fx.name] = False
        out_path = out_dir / (fx.name + ".md")
        judge_error = (judge_errors or {}).get(fx.name)
        if not out_path.exists():
            print("SKIP %-22s no output at %s" % (fx.name, out_path))
            if judge_error:
                print("     - the judge failed: %s" % judge_error)
            skipped += 1
            continue
        # A broken checks.json fails its own fixture, not the whole run.
        try:
            note, claims = read_run(out_dir, fx.name)
            fails = check(fx, out_path.read_text(encoding="utf-8"), note, claims)
            if not judge_error and require_claims and claims is None and judged(fx):
                fails.append("no judge result (%s.claims.json is missing)" % fx.name)
        except ValueError as e:
            fails = ["cannot check: %s" % e]
        if judge_error:
            fails.append("the judge failed: %s" % judge_error)
        if run_errors and run_errors.get(fx.name):
            fails.append("the run failed: %s" % run_errors[fx.name])
        print("%s %s" % ("PASS" if not fails else "FAIL", fx.name))
        for f in fails:
            print("     - " + f)
        if results is not None:
            results[fx.name] = not fails
        failed += bool(fails)
    passed = len(fixtures) - failed - skipped
    print("\n%d of %d fixtures passed%s" % (passed, len(fixtures), ", %d skipped (no output)" % skipped if skipped else ""))
    return 1 if failed or skipped or not fixtures else 0


def judged(fixture: Path) -> bool:
    """Whether run.py asks the judge about this fixture. Reviews and proofreads add no claims."""
    return load(fixture)[1].get("mode") not in ("review", "proofread")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="*", help="FIXTURE_DIR OUTPUT_FILE")
    ap.add_argument("--all", metavar="OUT_DIR", help="check OUT_DIR/<fixture>.md for every fixture")
    ap.add_argument("--note", help="change note file for a single check")
    args = ap.parse_args()
    if args.all and args.note:
        ap.error("--note works only for a single check; with --all, put <name>.note.md beside each output")
    if args.all:
        try:
            run_errors, judge_errors = read_errors(Path(args.all))
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            ap.error("cannot read %s: %r" % (Path(args.all) / "traces.json", e))
        return run_all(Path(args.all), args.paths or None, run_errors=run_errors, judge_errors=judge_errors)
    if len(args.paths) != 2:
        ap.error("give FIXTURE_DIR OUTPUT_FILE, or --all OUT_DIR")
    fixture, output = Path(args.paths[0]), Path(args.paths[1])
    # Read the note and claims saved beside the output, as --all does.
    note, claims = read_run(output.parent, output.stem)
    if args.note:
        note = Path(args.note).read_text(encoding="utf-8")
    fails = check(fixture, output.read_text(encoding="utf-8"), note, claims)
    for f in fails:
        print("- " + f)
    print("PASS" if not fails else "FAIL")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
