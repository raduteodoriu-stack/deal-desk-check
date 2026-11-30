"""DD-014 step 2: compile each standard clause and allowed variant into a pattern.

DEC-20 decision 1 (option A): the fixed wording is matched literally and every
{{slot}} becomes a typed capture, so recognising a clause and reading its values
is one step. Nothing here holds clause wording: it all comes from

- contracts/playbook_v1.json          standard wording + allowed variants (DD-006)
- contracts/template/standard_v1.json slot names, slot types and their regexes (DD-006)

Whitespace: the generator wraps prose at 78 characters, so any run of whitespace
in the wording (and inside a multi-word slot value such as a date) matches any run
of whitespace in the contract. Labelled lines (text slots) and order-table rows
are never wrapped, so those keep their line boundaries.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dealdesk.contracts.library import (
    CONTRACTS_DIR,
    SLOT,
    ContractError,
    load_manifest,
    load_playbook,
    variant_wordings,
)

PRECHECK_JSON = CONTRACTS_DIR / "precheck_v1.json"

# slot types whose value may be wrapped over two lines in prose
_FLEX_TYPES = {"date", "billing_frequency", "credit_schedule", "integer", "percent", "money", "code", "currency"}


@dataclass(frozen=True)
class ClausePattern:
    clause_id: str
    variant: str          # 'standard', a playbook standard_id ('CL-LAW-01.es') or a variant id
    status: str           # 'standard' or 'known_variant'
    wording: str          # wording with {{slots}}, as in the playbook
    slots: tuple[str, ...]
    regex: re.Pattern[str]


def load_precheck(path: Path = PRECHECK_JSON) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"can't read {path}: {exc}") from exc


def _flex(regex: str) -> str:
    """Let literal spaces inside a slot regex match any whitespace run (line wraps)."""
    return regex.replace(" ", r"\s+")


def _literal(text: str) -> str:
    """Fixed wording as a regex: words literal, any whitespace run flexible."""
    out = []
    pos = 0
    for m in re.finditer(r"\s+", text):
        out.append(re.escape(text[pos:m.start()]))
        out.append(r"\s+")
        pos = m.end()
    out.append(re.escape(text[pos:]))
    return "".join(out)


def slot_regex(name: str, manifest: dict[str, Any]) -> str:
    """Regex for one slot's value, from its type in standard_v1.json."""
    spec = manifest["slots"].get(name)
    if spec is None:
        raise ContractError(f"slot {name} is not declared in the template manifest")
    kind = spec["type"]
    types = manifest["slot_types"]
    if kind not in types:
        raise ContractError(f"slot {name} has unknown type {kind}")
    if kind == "order_table":
        t = types["order_table"]
        return re.escape(t["header"]) + r"(?:[ \t]*\n" + t["regex"] + r")+"
    if kind == "text":
        return r"[^\n]*?[^\s\n]"  # to the end of its labelled line, no trailing spaces
    regex = types[kind]["regex"]
    return _flex(regex) if kind in _FLEX_TYPES else regex


def group_name(slot: str) -> str:
    return "s_" + slot


def compile_wording(wording: str, manifest: dict[str, Any]) -> tuple[re.Pattern[str], tuple[str, ...]]:
    parts: list[str] = [r"\A\s*"]
    seen: list[str] = []
    pos = 0
    for m in SLOT.finditer(wording):
        parts.append(_literal(wording[pos:m.start()]))
        name = m.group(1)
        if name in seen:
            parts.append(f"(?P={group_name(name)})")
        else:
            parts.append(f"(?P<{group_name(name)}>{slot_regex(name, manifest)})")
            seen.append(name)
        pos = m.end()
    parts.append(_literal(wording[pos:]))
    parts.append(r"\s*\Z")
    return re.compile("".join(parts)), tuple(seen)


def build_patterns(manifest: dict[str, Any] | None = None,
                   playbook: dict[str, Any] | None = None) -> dict[str, list[ClausePattern]]:
    """{clause_id: [patterns]} for every clause in the template, standard first.

    A playbook standard listed under two names (CL-LAW-01: 'standard' and
    'CL-LAW-01.es') gives one pattern, named by the playbook's standard_id."""
    manifest = manifest or load_manifest()
    playbook = playbook or load_playbook()
    wordings = variant_wordings(playbook)
    std_ids = {e["clause_id"]: (e.get("standard_id") or "standard") for e in playbook["clauses"]}
    out: dict[str, list[ClausePattern]] = {}
    for clause in manifest["clauses"]:
        cid = clause["clause_id"]
        if cid not in wordings:
            raise ContractError(f"{cid} is in the template but not in the playbook")
        std_id = std_ids[cid]
        pats: list[ClausePattern] = []
        seen_text: set[str] = set()
        for vid, text in wordings[cid].items():
            if text in seen_text:
                continue
            seen_text.add(text)
            is_std = vid in ("standard", std_id)
            name = std_id if is_std else vid
            regex, slots = compile_wording(text, manifest)
            pats.append(ClausePattern(cid, name, "standard" if is_std else "known_variant", text, slots, regex))
        out[cid] = pats
    return out
