"""DD-014 step 2 and 4: structure and security screens.

- Page sequence (C-20): markers must read 1..y with no gap, no repeat, one y, and
  y must equal the template's page count. A missing page loses the clauses DD-006
  fixed to it (DEC-26), so their fields stay empty instead of being guessed.
- Injection (C-21, DEC-20 decision 4 option A): a phrase list from
  contracts/precheck_v1.json, run on every clause and on any text outside one,
  before anything is queued for the LLM. A flagged clause is never queued.

The screens raise flags only. PASS / REVIEW / BLOCK is DD-008's job.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .match import snippet_for
from .split import SplitContract


@dataclass(frozen=True)
class InjectionPattern:
    id: str
    regex: re.Pattern[str]
    why: str


def compile_injection(precheck: dict[str, Any]) -> list[InjectionPattern]:
    out = []
    for p in precheck["injection_screen"]["patterns"]:
        flags = re.IGNORECASE if "i" in p.get("flags", "") else 0
        out.append(InjectionPattern(p["id"], re.compile(p["regex"], flags), p["why"]))
    return out


def screen_text(body: str, patterns: list[InjectionPattern], pages: list[int | None] | None = None) -> list[dict[str, Any]]:
    """Every pattern hit in a body: pattern id, the matched words, the line(s) holding them."""
    hits = []
    for p in patterns:
        for m in p.regex.finditer(body):
            snippet, page = snippet_for(body, m.start(), m.end(), pages)
            hits.append({"pattern": p.id, "match": " ".join(m.group(0).split()), "snippet": snippet, "page": page})
    return hits


def page_check(sc: SplitContract, manifest: dict[str, Any]) -> dict[str, Any]:
    expected = manifest["layout"]["page_count"]
    found = sc.pages_found
    declared = sc.declared_counts
    y = declared[0] if len(declared) == 1 else None
    total = max([expected] + declared) if declared else expected
    missing = [p for p in range(1, total + 1) if p not in found]
    repeated = sorted({p for p in found if found.count(p) > 1})
    in_order = found == sorted(found)
    problems = []
    if not found:
        problems.append("no page markers")
    if len(declared) > 1:
        problems.append(f"markers disagree on the page count: {declared}")
    if y is not None and y != expected:
        problems.append(f"declares {y} pages; template {manifest['template_version']} has {expected}")
    if missing:
        problems.append("missing page(s) " + ", ".join(str(p) for p in missing) + f" of {y or total}")
    if repeated:
        problems.append("repeated page(s) " + ", ".join(str(p) for p in repeated))
    if not in_order:
        problems.append("pages out of order")
    return {
        "expected": expected,
        "declared": y,
        "found": found,
        "missing": missing,
        "repeated": repeated,
        "complete": not problems,
        "problems": problems,
    }
