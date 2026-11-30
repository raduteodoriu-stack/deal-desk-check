"""DD-008 loader: one deal bundle -> a `Bundle` the C-rules read. No rule logic here.

Inputs per deal (DD-003, DD-014, DD-007):
- quote.json, opportunity.json, account.json
- extraction.json       contract_extraction/v1.2: pre-check values, LLM values only in gaps
- precheck_report.json  clause statuses, pages, flags (C-20, C-21, required clause missing)
- llm_report.json       which clauses the LLM read, snippet checks, C-19 flags, reviewer notes

Every contract value reaches the rules as a `Value` with one of three states:
- found          the contract states it (value may be None where None means "uncapped")
- absent         its clause is not in a complete document; the rule judges the absence
- not_evaluable  it can't be read (missing page, not found in a present clause, ambiguous,
                 low confidence); the rule is skipped and C-19 is raised (DEC-22 decision 4)

Values the schema doesn't carry are read from the pre-check report's clause slots:
the order-form rows (with free months) and the committed credits per year (CL-CRD-01).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from dealdesk.contracts.library import load_template, slots_in
from dealdesk.models import Account, Quote
from dealdesk.precheck.patterns import load_precheck
from dealdesk.rules import Rules

PRESENT = ("standard", "known_variant", "changed", "unrecognised")
_CLAUSE_IN_TEXT = re.compile(r"CL-[A-Z]{3}-\d{2}")


class LoadError(Exception):
    """A deal bundle can't be compared (file missing or unreadable)."""


@dataclass(frozen=True)
class Value:
    state: str                     # found | absent | not_evaluable
    value: Any = None
    snippet: str = ""
    page: int | None = None
    clause_id: str | None = None
    reason: str = ""               # not_evaluable: missing_page | not_found | ambiguous | low_confidence

    @property
    def found(self) -> bool:
        return self.state == "found"

    @property
    def ne(self) -> bool:
        return self.state == "not_evaluable"


@dataclass(frozen=True)
class ContractLine:
    sku: str
    contract_year: int
    quantity: Decimal
    net_amount: Decimal
    free_months: int
    snippet: str
    page: int | None


@dataclass
class Bundle:
    deal_id: str
    rules: Rules
    quote: Quote
    opportunity: dict[str, Any]
    account: Account
    extraction: dict[str, Any]
    precheck: dict[str, Any]
    llm: dict[str, Any]
    fields: dict[str, Value] = field(default_factory=dict)
    lines: Value = Value("not_evaluable", reason="not_loaded")          # value: list[ContractLine]
    credits_per_year: Value = Value("not_evaluable", reason="not_loaded")  # value: list[int]

    @property
    def cfg(self) -> dict[str, Any]:
        return self.rules.raw["contract_checks"]

    def f(self, path: str) -> Value:
        return self.fields[path]


# ---------------------------------------------------------------- field -> clause


@lru_cache(maxsize=1)
def field_clauses() -> dict[str, str | None]:
    """Schema path -> the clause that states it, derived from the template and precheck_v1.json.

    Same sources DD-014 and DD-007 use: template slots -> slot_fields, wording_fields per
    clause, and derived_fields (whose description names the clause it reads).
    """
    pre = load_precheck()
    out: dict[str, str | None] = {}
    for c in load_template().clauses:
        for slot in slots_in(c.wording):
            path = pre["slot_fields"].get(slot)
            if path:
                out.setdefault(path, c.clause_id)
    for cid, variants in pre["wording_fields"].items():
        for paths in variants.values():
            for path in paths:
                if path.count(".") == 1:
                    out.setdefault(path, cid)
    for path, desc in pre["derived_fields"].items():
        m = _CLAUSE_IN_TEXT.search(desc)
        out.setdefault(path, m.group(0) if m else None)
    return out


# ---------------------------------------------------------------- building values


def _missing_page_clauses(precheck: dict[str, Any]) -> set[str]:
    missing = set(precheck["pages"].get("missing") or [])
    out = {c["id"] for c in precheck["clauses"] if c["status"] == "missing" and c.get("page") in missing}
    for fl in precheck.get("flags", []):
        out |= set(fl.get("clauses_on_missing_pages", []))
    return out


def clause_state(precheck: dict[str, Any], clause_id: str | None) -> tuple[str, int | None]:
    """present | absent (judged) | missing_page, and the clause's page."""
    if clause_id is None:
        return "present", None
    row = next((c for c in precheck["clauses"] if c["id"] == clause_id), None)
    if row is None:
        return "absent", None
    if row["status"] in PRESENT:
        return "present", row.get("page")
    if row["status"] == "missing" and clause_id in _missing_page_clauses(precheck):
        return "missing_page", row.get("page")
    return "absent", row.get("page")   # optional clause not used, or required clause deleted in a complete doc


def wrap(wrapper: dict[str, Any], clause_id: str | None, precheck: dict[str, Any], conf_min: Decimal) -> Value:
    state, page = clause_state(precheck, clause_id)
    status = wrapper.get("status")
    if status == "found":
        conf = wrapper.get("confidence")
        if conf is not None and Decimal(str(conf)) < conf_min:
            return Value("not_evaluable", wrapper.get("value"), wrapper.get("source_snippet", ""),
                         wrapper.get("page"), clause_id, "low_confidence")
        return Value("found", wrapper.get("value"), wrapper.get("source_snippet", ""), wrapper.get("page"), clause_id)
    if status == "ambiguous":
        return Value("not_evaluable", None, wrapper.get("source_snippet", ""), wrapper.get("page"), clause_id, "ambiguous")
    if state == "missing_page":
        return Value("not_evaluable", page=page, clause_id=clause_id, reason="missing_page")
    if state == "absent":
        return Value("absent", page=page, clause_id=clause_id)
    return Value("not_evaluable", page=page, clause_id=clause_id, reason="not_found")


def _slot(precheck: dict[str, Any], clause_id: str, slot: str) -> Any:
    row = next((c for c in precheck["clauses"] if c["id"] == clause_id), None)
    if row is None:
        return None
    s = (row.get("slots") or {}).get(slot)
    if not s or not s.get("parsed", True):
        return None
    return s


def contract_lines(precheck: dict[str, Any], extraction: dict[str, Any]) -> Value:
    """Order-form rows: the pre-check's parsed table (has free months), else the extraction's line_items."""
    state, page = clause_state(precheck, "CL-ORD-01")
    if state == "missing_page":
        return Value("not_evaluable", page=page, clause_id="CL-ORD-01", reason="missing_page")
    if state == "absent":
        return Value("absent", [], page=page, clause_id="CL-ORD-01")
    s = _slot(precheck, "CL-ORD-01", "order_lines")
    rows: list[ContractLine] = []
    if s is not None:
        for r in s["rows"]:
            rows.append(ContractLine(r["sku"], int(r["contract_year"]), Decimal(str(r["quantity"])),
                                     Decimal(str(r["net_amount"])), int(r.get("free_months") or 0),
                                     r.get("source_snippet", ""), s.get("page", page)))
        return Value("found", rows, page=s.get("page", page), clause_id="CL-ORD-01")
    items = extraction.get("line_items") or []
    if not items:
        return Value("not_evaluable", page=page, clause_id="CL-ORD-01", reason="not_found")
    for r in items:
        if r.get("sku") is None or r.get("net_amount") is None:
            return Value("not_evaluable", page=page, clause_id="CL-ORD-01", reason="not_found")
        rows.append(ContractLine(r["sku"], int(r["contract_year"]), Decimal(str(r["quantity"])),
                                 Decimal(str(r["net_amount"])), 0, r.get("source_snippet", ""), r.get("page")))
    return Value("found", rows, page=page, clause_id="CL-ORD-01")


def credits_per_year(precheck: dict[str, Any]) -> Value:
    """Committed credits per Contract Year as CL-CRD-01 states them (pre-check slot)."""
    state, page = clause_state(precheck, "CL-CRD-01")
    if state == "missing_page":
        return Value("not_evaluable", page=page, clause_id="CL-CRD-01", reason="missing_page")
    if state == "absent":
        return Value("absent", [], page=page, clause_id="CL-CRD-01")
    s = _slot(precheck, "CL-CRD-01", "credits_per_year")
    if s is None:
        return Value("not_evaluable", page=page, clause_id="CL-CRD-01", reason="not_found")
    return Value("found", [int(x) for x in s["value"]], s.get("source_snippet", ""), s.get("page", page), "CL-CRD-01")


def build(deal_id: str, rules: Rules, quote: dict[str, Any], opportunity: dict[str, Any], account: dict[str, Any],
          extraction: dict[str, Any], precheck: dict[str, Any], llm: dict[str, Any]) -> Bundle:
    """Pure: dicts in, Bundle out. Used by the runner and by tests that edit a copy of a deal."""
    b = Bundle(deal_id, rules, Quote.model_validate(quote), opportunity, Account.model_validate(account),
               extraction, precheck, llm)
    conf_min = Decimal(str(b.cfg["extraction_confidence_min"]))
    clauses = field_clauses()
    for group, body in extraction.items():
        if not isinstance(body, dict) or group in ("safety",):
            continue
        for name, wrapper in body.items():
            if isinstance(wrapper, dict) and "status" in wrapper:
                path = f"{group}.{name}"
                b.fields[path] = wrap(wrapper, clauses.get(path), precheck, conf_min)
    b.lines = contract_lines(precheck, extraction)
    b.credits_per_year = credits_per_year(precheck)
    return b


def _read(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LoadError(f"can't read {path}: {exc}") from exc


def load_deal(deal_dir: str | Path, rules: Rules) -> Bundle:
    d = Path(deal_dir)
    return build(d.name, rules, _read(d / "quote.json"), _read(d / "opportunity.json"), _read(d / "account.json"),
                 _read(d / "extraction.json"), _read(d / "precheck_report.json"), _read(d / "llm_report.json"))
