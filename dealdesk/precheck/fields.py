"""DD-014 step 8: write what the pre-check read into `contract_extraction/v1.2`.

Only clauses that matched the standard or an allowed variant fill fields here.
Fields of changed, unrecognised, missing or absent clauses stay `not_found` with
an empty snippet; DD-007 fills the ones it can from the queued clauses, and the
pre-check value wins wherever both exist (DD-014 card, "Deterministic wins").

Every filled field carries the line(s) it was read from as `source_snippet`
(whitespace-normalised, verbatim) and the page. Confidence is 1.0: a full pattern
match is not a judgement.

Which slot fills which field, and what a fixed wording means as a value, comes
from contracts/precheck_v1.json. The few derived fields are listed there too.
"""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from .match import ClauseResult, evidence_snippet, snippet_for
from . import order_form

SCHEMA_VERSION = "contract_extraction/v1.2"

FIELD_GROUPS = {
    "document": ["contract_number", "quote_reference", "page_count_declared"],
    "parties": ["customer_legal_name", "customer_vat_id", "vendor_legal_name"],
    "signatures": ["customer_signed", "vendor_signed", "customer_signature_date", "vendor_signature_date"],
    "term": ["start_date", "end_date", "term_months", "currency"],
    "billing": ["payment_terms_days", "billing_frequency"],
    "renewal": ["auto_renewal", "non_renewal_notice_days", "renewal_uplift_cap_pct", "renewal_uplift_cap_basis",
                "renewal_uplift_cap_cycles", "renewal_uplift_cap_applies_to"],
    "exits": ["opt_out_present", "opt_out_date", "opt_out_notice_days"],
    "credits": ["credit_rollover_pct", "bonus_credits"],
    "legal": ["liability_cap_months", "governing_law"],
}


def not_found() -> dict[str, Any]:
    return {"value": None, "source_snippet": "", "page": None, "confidence": 1.0, "status": "not_found"}


def found(value: Any, snippet: str, page: int | None) -> dict[str, Any]:
    return {"value": value, "source_snippet": snippet, "page": page, "confidence": 1.0, "status": "found"}


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def empty_extraction() -> dict[str, Any]:
    out: dict[str, Any] = {"schema_version": SCHEMA_VERSION}
    for group, names in FIELD_GROUPS.items():
        out[group] = {n: not_found() for n in names}
    out["line_items"] = []
    out["total_contract_value_stated"] = not_found()
    out["legal"]["other_non_standard_clauses"] = []
    out["safety"] = {"embedded_instructions_detected": False, "snippet": ""}
    return out


def _set(ext: dict[str, Any], path: str, wrapper: dict[str, Any]) -> None:
    group, name = path.split(".", 1)
    ext[group][name] = wrapper


def _span_snippet(c: ClauseResult, first: str, last: str) -> tuple[str, int | None]:
    a, b = c.slots[first], c.slots[last]
    return snippet_for(c.body, min(a.start, b.start), max(a.end, b.end), c.body_pages)


def build_extraction(results: dict[str, ClauseResult], pages: dict[str, Any], marker_line: str | None,
                     injection_hits: list[dict[str, Any]], precheck: dict[str, Any],
                     rules: dict[str, Any], llm_queue: list[str]) -> dict[str, Any]:
    ext = empty_extraction()
    slot_fields: dict[str, str] = precheck["slot_fields"]
    wording_fields: dict[str, dict[str, dict[str, Any]]] = precheck["wording_fields"]

    # document.page_count_declared: the y of 'Page x of y'
    if pages["declared"] is not None and marker_line:
        ext["document"]["page_count_declared"] = found(pages["declared"], marker_line, pages["found"][0] if pages["found"] else None)

    bonus_expiry = None
    for cid, c in results.items():
        if c.status not in ("standard", "known_variant"):
            continue
        # 1. slot values
        for name, sv in c.slots.items():
            path = slot_fields.get(name)
            if path and sv.parsed and sv.value is not None:
                _set(ext, path, found(sv.value, sv.snippet, sv.page))
        # 2. values that the wording itself states
        for path, spec in (wording_fields.get(cid, {}).get(c.variant or "", {})).items():
            ev = evidence_snippet(c.body, spec["evidence"], c.body_pages)
            if ev is None:  # guarded by a test; never expected
                continue
            if path == "credits.bonus_credits.expiry":
                bonus_expiry = spec["value"]
                continue
            _set(ext, path, found(spec["value"], ev[0], ev[1] or c.page))

    # 3. derived fields
    ref = results.get("CL-REF-01")
    if ref and ref.status in ("standard", "known_variant"):
        qn, qv = ref.slots.get("quote_number"), ref.slots.get("quote_version")
        if qn and qv and qn.parsed and qv.parsed:
            snip, page = _span_snippet(ref, "quote_number", "quote_version")
            ext["document"]["quote_reference"] = found(f"{qn.value} v{qv.value}", snip, page or ref.page)

    sig = results.get("CL-SIG-01")
    if sig and sig.status in ("standard", "known_variant"):
        for party in ("customer", "vendor"):
            name, when = sig.slots.get(f"{party}_signatory_name"), sig.slots.get(f"{party}_signature_date")
            if name and when and name.parsed and when.parsed:
                snip, page = _span_snippet(sig, f"{party}_signatory_name", f"{party}_signature_date")
                ext["signatures"][f"{party}_signed"] = found(True, snip, page or sig.page)

    opt = results.get("CL-OPT-01")
    start = ext["term"]["start_date"]
    if opt and opt.status in ("standard", "known_variant") and start["status"] == "found":
        month = opt.slots.get("opt_out_month")
        if month and month.parsed:
            when = add_months(date.fromisoformat(start["value"]), month.value)
            ext["exits"]["opt_out_date"] = found(when.isoformat(), month.snippet, month.page)

    bon = results.get("CL-BON-01")
    if bon and bon.status in ("standard", "known_variant"):
        sched = bon.slots.get("bonus_credits_per_year")
        if sched and sched.parsed:
            value = [{"contract_year": i, "quantity": q, "expiry": bonus_expiry} for i, q in enumerate(sched.value, start=1)]
            ext["credits"]["bonus_credits"] = found(value, sched.snippet, sched.page)

    ord_ = results.get("CL-ORD-01")
    if ord_ and ord_.status in ("standard", "known_variant") and "order_lines" not in ord_.unparsed:
        table = ord_.slots["order_lines"]
        offset = table.start
        for row in ord_.rows:
            at = ord_.body.find(row.row_text, offset)
            snip, page = snippet_for(ord_.body, at, at + len(row.row_text), ord_.body_pages) if at >= 0 else (row.row_text, None)
            ext["line_items"].append({
                "sku": row.sku,
                "description": row.description,
                "contract_year": row.contract_year,
                "quantity": row.quantity,
                "unit_price": None,
                "discount_pct": None,
                "net_amount": row.net_amount,
                # unknown SKU: one-off, as the quote engine counts it (DEC-25); DD-008 raises C-07
                "line_type": order_form.line_type(row.sku, rules) or "one_off",
                "source_snippet": snip,
                "page": page or ord_.page,
                "confidence": 1.0,
            })

    if injection_hits:
        ext["safety"] = {"embedded_instructions_detected": True, "snippet": injection_hits[0]["snippet"][:300]}

    queued = llm_queue
    ext["notes"] = ("Deterministic pre-check (DD-014): fields read from standard and approved clauses only. "
                    + ("Fields of " + ", ".join(queued) + " are left for DD-007." if queued else "No clause needs the LLM."))
    return ext


def to_json(obj: Any) -> Any:
    """Decimal -> int or float only when writing JSON (the schema asks for numbers)."""
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if isinstance(obj, dict):
        return {k: to_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_json(v) for v in obj]
    return obj
