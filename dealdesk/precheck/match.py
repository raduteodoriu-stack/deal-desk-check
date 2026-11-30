"""DD-014 step 3: match each clause, read its slots, fingerprint it, diff it if changed.

Status per clause (DD-014 card):
- standard       the body is the standard wording with the deal's values in the slots
- known_variant  the body is an allowed playbook variant with values in the slots
- changed        a known clause ID whose wording matches neither (word diff stored)
- unrecognised   a clause ID the template doesn't know, or text that isn't a clause
- missing        a required clause that isn't there, or any clause on a missing page
- absent         an optional clause (CL-OPT-01, CL-BON-01) not in a complete document

DEC-20 decision 2 (A): changed clauses get a word-level diff against the closest
standard or variant. Decision 5 (A): a slot that matches its type's regex but
still isn't a valid value (31 February) is left empty and the clause is queued.
"""
from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from dealdesk.contracts.library import normalise
from . import order_form
from .patterns import ClausePattern, group_name, slot_regex
from .split import Block

SNIPPET_MAX = 300


@dataclass
class SlotValue:
    name: str
    value: Any            # typed value, or None when the text couldn't be read
    raw: str              # the slot text as written
    snippet: str          # the line(s) holding it, whitespace-normalised
    page: int | None
    parsed: bool = True
    start: int = 0        # span of the value in the clause body
    end: int = 0


@dataclass
class ClauseResult:
    clause_id: str
    status: str
    page: int | None
    line_no: int | None = None
    number: str | None = None
    heading_matches: bool | None = None
    variant: str | None = None
    closest: str | None = None
    fingerprint: str | None = None
    slots: dict[str, SlotValue] = field(default_factory=dict)
    rows: list[order_form.OrderRow] = field(default_factory=list)
    diff: list[list[str]] = field(default_factory=list)
    text: str | None = None
    unparsed: list[str] = field(default_factory=list)
    reason: str | None = None
    flags: list[str] = field(default_factory=list)
    body: str = ""
    body_pages: list[int | None] = field(default_factory=list)

    @property
    def needs_llm(self) -> bool:
        return self.status in ("changed", "unrecognised") or bool(self.unparsed)


def sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- snippets


def _line_spans(body: str) -> list[tuple[int, int]]:
    spans, pos = [], 0
    for line in body.split("\n"):
        spans.append((pos, pos + len(line)))
        pos += len(line) + 1
    return spans


def snippet_for(body: str, start: int, end: int, pages: list[int | None] | None = None) -> tuple[str, int | None]:
    """The whole line(s) holding body[start:end], whitespace-normalised, at most
    300 characters (cut around the value if longer). Returns (snippet, page)."""
    spans = _line_spans(body)
    first = next(i for i, (s, e) in enumerate(spans) if e >= start)
    last = next(i for i, (s, e) in enumerate(spans) if e >= end)
    lo, hi = spans[first][0], spans[last][1]
    text = normalise(body[lo:hi])
    if len(text) > SNIPPET_MAX:
        value = normalise(body[start:end])
        at = max(0, text.find(value))
        left = max(0, at - (SNIPPET_MAX - len(value)) // 2)
        text = text[left:left + SNIPPET_MAX].strip()
    page = pages[first] if pages and first < len(pages) else None
    return text, page


def evidence_snippet(body: str, phrase: str, pages: list[int | None] | None = None) -> tuple[str, int | None] | None:
    """Snippet for a fixed-wording value: the line(s) holding the evidence phrase."""
    m = re.search(r"\s+".join(re.escape(w) for w in phrase.split()), body)
    if not m:
        return None
    return snippet_for(body, m.start(), m.end(), pages)


# ---------------------------------------------------------------- slot values


def parse_slot(name: str, raw: str, manifest: dict[str, Any]) -> Any:
    kind = manifest["slots"][name]["type"]
    if kind == "date":
        d = order_form.parse_date(raw)
        return d.isoformat() if d else None
    if kind == "integer":
        return order_form.parse_int(raw)
    if kind == "money":
        return order_form.parse_money(raw)
    if kind == "percent":
        return order_form.parse_percent(raw)
    if kind == "credit_schedule":
        return order_form.parse_schedule(raw)
    if kind == "billing_frequency":
        return order_form.parse_billing(raw, manifest["slot_types"]["billing_frequency"]["values"])
    if kind in ("text", "code", "currency"):
        value = raw.strip()
        return value or None
    if kind == "order_table":
        return raw  # rows are read by order_form.parse_order_table
    return None


def _masked(body: str, m: re.Match[str], slots: tuple[str, ...]) -> str:
    spans = []
    for name in slots:
        g = group_name(name)
        spans.append((m.start(g), m.end(g), name))
    out, pos = [], 0
    for s, e, name in sorted(spans):
        out.append(body[pos:s])
        out.append("{{" + name + "}}")
        pos = e
    out.append(body[pos:])
    return "".join(out)


# ---------------------------------------------------------------- diff


def _prefill(wording: str, body: str, manifest: dict[str, Any]) -> str:
    """Fill the slots of a wording with the values the changed body still states
    in the same place, so the diff shows wording changes, not slot values."""
    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        before = wording[:m.start()].split()[-3:]
        after = wording[m.end():].split()[:3]
        value = slot_regex(name, manifest)
        for ctx in (
            r"\s+".join(map(re.escape, before)) + r"\s+(?P<v>" + value + ")" if before else None,
            r"(?P<v>" + value + r")" + re.escape(wording[m.end():m.end() + 1]) if wording[m.end():m.end() + 1].strip() else None,
            r"(?P<v>" + value + r")\s+" + r"\s+".join(map(re.escape, after)) if after else None,
        ):
            if ctx:
                found = re.search(ctx, body)
                if found:
                    return normalise(found.group("v"))
        return m.group(0)

    return re.sub(r"\{\{([a-z0-9_]+)\}\}", repl, wording)


def word_diff(expected: str, found: str) -> list[list[str]]:
    """[['-', removed words], ['+', added words]] in reading order; equal runs omitted."""
    a, b = expected.split(), found.split()
    out: list[list[str]] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op in ("replace", "delete"):
            out.append(["-", " ".join(a[i1:i2])])
        if op in ("replace", "insert"):
            out.append(["+", " ".join(b[j1:j2])])
    return out


def closest(body: str, patterns: list[ClausePattern], manifest: dict[str, Any]) -> tuple[ClausePattern, str]:
    """The pattern whose (pre-filled) wording is most similar word-for-word."""
    words = normalise(body).split()
    best, best_text, best_ratio = None, "", -1.0
    for p in patterns:
        filled = normalise(_prefill(p.wording, body, manifest))
        ratio = difflib.SequenceMatcher(a=filled.split(), b=words, autojunk=False).ratio()
        if ratio > best_ratio:
            best, best_text, best_ratio = p, filled, ratio
    assert best is not None
    return best, best_text


# ---------------------------------------------------------------- matching


def match_block(block: Block, patterns: list[ClausePattern] | None, manifest: dict[str, Any],
                expected_heading: str | None) -> ClauseResult:
    body = block.body
    res = ClauseResult(block.clause_id, "unrecognised", block.page, block.line_no, block.number,
                       heading_matches=(block.heading_line == expected_heading) if expected_heading else None,
                       body=body, body_pages=block.body_pages)
    if patterns is None:
        res.reason = "clause ID not in the template"
        res.text = normalise(body)
        res.fingerprint = sha256(normalise(body))
        return res
    for p in patterns:
        m = p.regex.fullmatch(body)
        if not m:
            continue
        res.status, res.variant = p.status, p.variant
        res.fingerprint = sha256(normalise(_masked(body, m, p.slots)))
        for name in p.slots:
            g = group_name(name)
            raw = m.group(g)
            snip, page = snippet_for(body, m.start(g), m.end(g), block.body_pages)
            value = parse_slot(name, raw, manifest)
            if manifest["slots"][name]["type"] == "order_table":
                rows, bad = order_form.parse_order_table(raw, manifest["slot_types"]["order_table"]["header"])
                res.rows = rows
                if bad or not rows:
                    res.unparsed.append(name)
                    value = None
                else:
                    value = len(rows)
            sv = SlotValue(name, value, raw, snip, page or block.page, value is not None, m.start(g), m.end(g))
            if value is None and name not in res.unparsed:
                res.unparsed.append(name)
            res.slots[name] = sv
        return res
    best, filled = closest(body, patterns, manifest)
    res.status, res.closest = "changed", best.variant
    res.diff = word_diff(filled, normalise(body))
    res.text = normalise(body)
    res.fingerprint = sha256(normalise(body))
    return res
