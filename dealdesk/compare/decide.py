"""DD-008 decision: run every C-rule, raise C-19 for what couldn't be read, link knock-ons,
apply `outcome_precedence`, and build the `contract_check_result/v1` JSON.

Code decides; a person books. BLOCK and REVIEW are cleared in Salesforce by a named
Deal Desk user with one of the reason codes in the rules JSON (DD-005).
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from dealdesk.precheck.patterns import load_precheck

from .load import Bundle
from .normalise import words_to_int
from .rules import CHECKS, FOLLOWS_FROM, Finding, NotEvaluable, severity

RESULT_SCHEMA = "contract_check_result/v1"
NE_REASONS = {
    "missing_page": "on a missing page",
    "not_found": "not found in a clause that is present",
    "ambiguous": "the contract states conflicting values",
    "low_confidence": "confidence under extraction_confidence_min",
    "no_segment": "no platform SKU to find the segment's notice band",
}


def _leaf_path(b: Bundle, leaf: str) -> str | None:
    if leaf == "opt_out_month":                        # DD-007 helper slot -> derived field
        return "exits.opt_out_date"
    return next((p for p in b.fields if p.split(".", 1)[1] == leaf), None)


_WORDS_AND_DIGITS = re.compile(r"^(?P<words>[A-Za-z][A-Za-z\- ]*?) \((?P<digits>\d+)\)$")
_SLOT = re.compile(r"^\{\{(?P<slot>[a-z0-9_]+)\}\}$")


def format_only(b: Bundle, clause: dict[str, Any], llm_clause: dict[str, Any]) -> bool:
    """DEC-41 carve-out from DEC-38, deterministic and narrow.

    A changed clause counts as a format-only change when, against its closest known
    wording, every difference is one template slot written as number words followed by
    the same number in digits ('forty-five (45)'), the words spell that number, and the
    value the LLM returned for the slot's field equals it. Any other edit, or words and
    digits that disagree ('thirty (45)'), stays under DEC-38.
    """
    diff = clause.get("diff") or []
    if not diff or len(diff) % 2 or not clause.get("closest"):
        return False
    slot_fields = load_precheck()["slot_fields"]
    fields = llm_clause.get("fields") or {}
    for i in range(0, len(diff), 2):
        (op1, old), (op2, new) = diff[i], diff[i + 1]
        m_slot, m_new = _SLOT.match(old.strip()), _WORDS_AND_DIGITS.match(new.strip())
        if op1 != "-" or op2 != "+" or not m_slot or not m_new:
            return False
        number = int(m_new["digits"])
        if words_to_int(m_new["words"]) != number:
            return False
        path = slot_fields.get(m_slot["slot"])
        got = (fields.get(path.split(".", 1)[1]) if path else None) or {}
        if got.get("status") != "found" or got.get("value") is None or Decimal(str(got["value"])) != number:
            return False
    return True


def changed_but_standard(b: Bundle, findings: list[Finding], nes: list[NotEvaluable]) -> list[Finding]:
    """DEC-38: a clause DD-014 marked `changed` whose LLM values all pass their rules is REVIEW, never PASS."""
    status = {c["id"]: c["status"] for c in b.precheck["clauses"]}
    out: list[Finding] = []
    for c in b.llm.get("clauses", []):
        cid = c.get("clause_id")
        if c.get("status") != "ok" or status.get(cid) != "changed":
            continue
        filled = []
        for leaf, w in (c.get("fields") or {}).items():
            path = _leaf_path(b, leaf)
            if w.get("status") == "found" and path:
                filled.append(path)
        if not filled or c.get("other_non_standard_clauses"):
            continue
        row = next(r for r in b.precheck["clauses"] if r["id"] == cid)
        if format_only(b, row, c):
            continue                                   # DEC-41: values still checked by their own rules
        touched = {f.field for f in findings if f.rule != "C-19"} | {n.field for n in nes}
        if touched.isdisjoint(filled):
            out.append(Finding("C-19", severity(b, "C-19"), f"clause {cid} changed, values standard",
                               "wording change explained or values that differ", "changed_but_standard_values",
                               cid, c.get("fields", {}).get(next(iter(c["fields"])), {}).get("page"),
                               note="DEC-38: the wording changed but every value the LLM read equals the "
                                    "standard or approved term; a person confirms the meaning did not change. "
                                    f"Fields: {', '.join(sorted(filled))}"))
    return out


def not_evaluable_findings(b: Bundle, nes: list[NotEvaluable]) -> list[Finding]:
    """One C-19 per field that some rule couldn't evaluate (DEC-22 decision 4)."""
    seen: dict[str, Finding] = {}
    for n in nes:
        f = seen.get(n.field)
        if f is None:
            seen[n.field] = Finding("C-19", severity(b, "C-19"), f"{n.field} not evaluable", "a readable value",
                                    NE_REASONS.get(n.reason, n.reason), n.field, n.page,
                                    note=f"needed by {n.rule}" + (f"; clause {n.clause_id}" if n.clause_id else ""))
            seen[n.field].cause = n.reason
        elif n.rule not in f.note:
            f.note = f.note.replace("needed by ", f"needed by {n.rule}, ", 1)
    return list(seen.values())


def link_knock_ons(findings: list[Finding]) -> None:
    failed = {f.rule for f in findings}
    for f in findings:
        parent = FOLLOWS_FROM.get(f.rule)
        if not parent or parent not in failed:
            continue
        if f.rule == "C-19" and f.cause != "missing_page":
            continue
        f.follows_from = parent


def outcome(b: Bundle, findings: list[Finding]) -> str:
    order = b.cfg["outcome_precedence"]                # e.g. ["BLOCK", "REVIEW", "PASS"]
    sevs = {f.severity for f in findings}
    for level in order:
        if level in sevs:
            return level
    return order[-1]


def _rule_order(rule: str) -> int:
    return int(rule.split("-")[1])


def evaluate(b: Bundle, run_id: str = "R001") -> dict[str, Any]:
    findings: list[Finding] = []
    nes: list[NotEvaluable] = []
    for rule in sorted(CHECKS, key=_rule_order):
        for item in CHECKS[rule](b):
            (findings if isinstance(item, Finding) else nes).append(item)
    findings += not_evaluable_findings(b, nes)
    findings += changed_but_standard(b, findings, nes)
    link_knock_ons(findings)
    findings.sort(key=lambda f: (_rule_order(f.rule), f.item))

    rules_in_json = [r["id"] for r in b.cfg["rules"]]
    per_rule: dict[str, str] = {}
    for r in rules_in_json:
        sev = {f.severity for f in findings if f.rule == r}
        if "BLOCK" in sev:
            per_rule[r] = "BLOCK"
        elif "REVIEW" in sev:
            per_rule[r] = "REVIEW"
        elif any(n.rule == r for n in nes):
            per_rule[r] = "not_evaluable"
        else:
            per_rule[r] = "PASS"
    failed = sorted({f.rule for f in findings}, key=_rule_order)
    notes = [f"{c.get('clause_id')}: {n}" for c in b.llm.get("clauses", []) for n in (c.get("notes") or [])]
    status = {r["id"]: r for r in b.precheck["clauses"]}
    notes += [f"{c['clause_id']}: format-only change (DEC-41): number written in words and digits; value checked by its rule"
              for c in b.llm.get("clauses", []) if c.get("status") == "ok"
              and status.get(c.get("clause_id"), {}).get("status") == "changed"
              and format_only(b, status[c["clause_id"]], c)]
    totals = b.llm.get("totals", {})
    return {
        "schema_version": RESULT_SCHEMA,
        "deal_id": b.deal_id,
        "run_id": run_id,
        "check_key": f"{b.deal_id}-{run_id}",
        "rules_version": b.rules.version,
        "template_version": b.precheck.get("template_version"),
        "playbook_version": b.precheck.get("playbook_version"),
        "precheck_version": b.precheck.get("precheck_version"),
        "prompt_version": b.llm.get("prompt_version"),
        "llm": {"provider": b.llm.get("provider"), "model": b.llm.get("model")},
        "outcome": outcome(b, findings),
        "failed_rules": failed,
        "security_flag": any(f.security_flag for f in findings),
        "findings": [f.to_json() for f in findings],
        "not_evaluable": [n.to_json() for n in nes],
        "reviewer_notes": notes,
        "rule_status": per_rule,
        "summary": {
            "rules_checked": len(rules_in_json),
            "passed": sum(1 for s in per_rule.values() if s == "PASS"),
            "review": sum(1 for s in per_rule.values() if s == "REVIEW"),
            "block": sum(1 for s in per_rule.values() if s == "BLOCK"),
            "not_evaluable": sum(1 for s in per_rule.values() if s == "not_evaluable"),
            "llm_calls": totals.get("calls", 0),
            "llm_cost_eur": totals.get("cost_eur", "0.0000"),
        },
        "booking": "never automatic: BLOCK and REVIEW need a named Deal Desk user and a reason code "
                   f"({', '.join(b.cfg['override_reason_codes'])}); Finance books",
    }
