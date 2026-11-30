"""DD-008 C-rules: C-01 to C-23, one pure function each.

Each `check_cXX(b: Bundle) -> list[Finding | NotEvaluable]` reads only the bundle (no
files, no network). An empty list means the rule passed. Every threshold, suffix and
severity comes from `contract_checks` / `standard_terms` in the rules JSON.

"Expected" for terms that can be approved (DEC-22 decision 1): the quote's value if an
approval for the matching N-rule is recorded on the approved quote version, otherwise
the standard term from the rules.
C-19, C-20 and C-21 come from the pipeline itself (missing fields, pages, injection
screen); their functions read the pre-check and LLM reports. Known knock-ons are linked
afterwards in decide.py (FOLLOWS_FROM).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Union

from dealdesk.models import Quote, QuoteLine
from dealdesk.quote import add_months, bind_contract, committed_credits_by_year, contract_values

from .load import Bundle, ContractLine, Value
from .normalise import (money_str, name_similarity, normalise_name, normalise_vat, quarter, to_date, to_decimal,
                        to_money)

ZERO = Decimal("0")


@dataclass
class Finding:
    rule: str
    severity: str                    # BLOCK | REVIEW
    item: str
    expected: str
    found: str
    field: str | None = None         # schema path (or line/clause key) the finding is about
    page: int | None = None
    snippet: str = ""
    follows_from: str | None = None
    route_to: str | None = None
    security_flag: bool = False
    note: str = ""
    cause: str = ""                  # internal: why a C-19 was raised (missing_page, ...)

    def to_json(self) -> dict[str, Any]:
        out = {"rule": self.rule, "severity": self.severity, "item": self.item, "field": self.field,
               "expected": self.expected, "found": self.found, "page": self.page, "snippet": self.snippet}
        for k in ("follows_from", "route_to", "note"):
            if getattr(self, k):
                out[k] = getattr(self, k)
        if self.security_flag:
            out["security_flag"] = True
        return out


@dataclass
class NotEvaluable:
    rule: str
    field: str
    reason: str
    page: int | None = None
    clause_id: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {"rule": self.rule, "field": self.field, "reason": self.reason, "page": self.page,
                "clause_id": self.clause_id}


Result = list[Union[Finding, NotEvaluable]]


# ---------------------------------------------------------------- helpers


def severity(b: Bundle, rule: str, key: str = "fail") -> str:
    row = next(r for r in b.cfg["rules"] if r["id"] == rule)
    return row[key]


def tolerance(b: Bundle) -> Decimal:
    return Decimal(str(b.cfg["money_tolerance_eur"]))


def approved(quote: Quote, n_rule: str) -> bool:
    """An approval naming the N-rule, status Approved, on the quote version being booked."""
    return any(n_rule in (a.get("rules") or []) and a.get("status") == "Approved"
               and a.get("quote_version") == quote.version for a in quote.approvals)


def ne(rule: str, path: str, v: Value) -> NotEvaluable:
    return NotEvaluable(rule, path, v.reason, v.page, v.clause_id)


def shown(v: Value) -> str:
    if v.state == "absent":
        return "clause absent"
    if isinstance(v.value, list):
        return ", ".join(str(x) for x in v.value)
    if isinstance(v.value, bool):
        return "true" if v.value else "false"
    return "" if v.value is None else str(v.value)


def fnd(b: Bundle, rule: str, item: str, expected: Any, v: Value, path: str | None, sev: str | None = None,
        **kw: Any) -> Finding:
    return Finding(rule, sev or severity(b, rule), item, str(expected), kw.pop("found", None) or shown(v),
                   path, v.page, v.snippet, **kw)


def last_signature(b: Bundle) -> Value:
    cd, vd = b.f("signatures.customer_signature_date"), b.f("signatures.vendor_signature_date")
    for v in (cd, vd):
        if v.ne:
            return v
    dates = [to_date(v.value) for v in (cd, vd) if v.found and v.value]
    if not dates:
        return Value("absent")
    which = vd if to_date(vd.value) == max(dates) else cd
    return Value("found", max(dates), which.snippet, which.page, which.clause_id)


def quote_lines(q: Quote) -> list[QuoteLine]:
    """Lines compared against the order form. Bonus credits live in CL-BON-01 (C-23), not in the order form."""
    return [ln for ln in q.lines if not ln.bonus]


def by_sku_year(lines) -> dict[tuple[str, int], Decimal]:
    out: dict[tuple[str, int], Decimal] = {}
    for ln in lines:
        k = (ln.sku, ln.contract_year)
        out[k] = out.get(k, ZERO) + Decimal(str(ln.net_amount))
    return out


def simple_equal(b: Bundle, rule: str, path: str, item: str, expected: Any, cast: Callable[[Any], Any] = str) -> Result:
    v = b.f(path)
    if v.ne:
        return [ne(rule, path, v)]
    if v.state == "absent" or v.value is None or cast(v.value) != cast(expected):
        return [fnd(b, rule, item, expected, v, path)]
    return []


# ---------------------------------------------------------------- parties, signatures, money


def check_c01(b: Bundle) -> Result:
    """Both parties signed and dated."""
    out: Result = []
    for party in ("customer", "vendor"):
        signed, date = f"signatures.{party}_signed", f"signatures.{party}_signature_date"
        vs, vd = b.f(signed), b.f(date)
        # A signature block that is present but has no name or date is unsigned: judged, not C-19.
        vs, vd = (Value("absent", page=v.page, clause_id=v.clause_id) if v.ne and v.reason == "not_found" else v
                  for v in (vs, vd))
        if vs.ne or vd.ne:
            out.append(ne("C-01", signed if vs.ne else date, vs if vs.ne else vd))
            continue
        if not (vs.found and vs.value is True and vd.found and vd.value):
            out.append(fnd(b, "C-01", f"{party} signature", "signed and dated", vs if not vs.found else vd, signed,
                           found="not signed" if not (vs.found and vs.value) else "no signature date"))
    return out


def check_c02(b: Bundle) -> Result:
    """Customer legal name == Account legal name: normalised; near match REVIEW, else BLOCK."""
    path = "parties.customer_legal_name"
    v = b.f(path)
    if v.ne:
        return [ne("C-02", path, v)]
    expected = b.account.legal_name
    if not v.found or not v.value:
        return [fnd(b, "C-02", "customer legal name", expected, v, path)]
    sfx = b.cfg["legal_form_suffixes"]
    a, c = normalise_name(expected, sfx), normalise_name(str(v.value), sfx)
    if a == c:
        return []
    score = name_similarity(a, c)
    review_min = Decimal(str(b.cfg["name_similarity_review_min"]))
    sev = severity(b, "C-02", "near_match") if score >= review_min else severity(b, "C-02")
    return [fnd(b, "C-02", "customer legal name", expected, v, path, sev, note=f"similarity {score}")]


def check_c03(b: Bundle) -> Result:
    """Customer VAT ID == Account VAT ID after normalising; exact only."""
    path = "parties.customer_vat_id"
    v = b.f(path)
    if v.ne:
        return [ne("C-03", path, v)]
    expected = b.account.vat_id
    if not v.found or not v.value or normalise_vat(str(v.value)) != normalise_vat(str(expected or "")):
        return [fnd(b, "C-03", "customer VAT ID", expected, v, path)]
    return []


def check_c04(b: Bundle) -> Result:
    """Currency == EUR (rules) == quote currency."""
    path = "term.currency"
    v = b.f(path)
    if v.ne:
        return [ne("C-04", path, v)]
    want = b.rules.currency
    if b.quote.currency != want:
        return [Finding("C-04", severity(b, "C-04"), "quote currency", want, b.quote.currency, "quote.currency")]
    if not v.found or str(v.value).upper() != want:
        return [fnd(b, "C-04", "contract currency", want, v, path)]
    return []


def check_c05(b: Bundle) -> Result:
    return simple_equal(b, "C-05", "term.start_date", "start date", b.quote.start_date.isoformat())


def check_c06(b: Bundle) -> Result:
    return (simple_equal(b, "C-06", "term.term_months", "term months", b.quote.term_months, cast=lambda x: int(x))
            + simple_equal(b, "C-06", "term.end_date", "end date", b.quote.end_date.isoformat()))


def check_c07(b: Bundle) -> Result:
    """Same SKU set as the quote (bonus lines excluded: C-23)."""
    if b.lines.ne:
        return [ne("C-07", "line_items", b.lines)]
    got = {ln.sku for ln in (b.lines.value or [])}
    want = {ln.sku for ln in quote_lines(b.quote)}
    out: Result = []
    for sku in sorted(want - got):
        out.append(Finding("C-07", severity(b, "C-07"), f"SKU {sku}", "on the order form", "missing",
                           f"line_items[{sku}]", b.lines.page))
    for sku in sorted(got - want):
        row = next(ln for ln in b.lines.value if ln.sku == sku)
        out.append(Finding("C-07", severity(b, "C-07"), f"SKU {sku}", "not on the quote", "on the order form",
                           f"line_items[{sku}]", row.page, row.snippet))
    return out


def check_c08(b: Bundle) -> Result:
    """Net amount per SKU per contract year == quote, within money_tolerance_eur (SKUs on both sides)."""
    if b.lines.ne:
        return [ne("C-08", "line_items", b.lines)]
    rows: list[ContractLine] = b.lines.value or []
    want, got = by_sku_year(quote_lines(b.quote)), by_sku_year(rows)
    both_skus = {k[0] for k in want} & {k[0] for k in got}
    tol = tolerance(b)
    out: Result = []
    for key in sorted(set(want) | set(got)):
        sku, year = key
        if sku not in both_skus:
            continue                                   # whole SKU missing or extra: C-07
        exp, act = want.get(key), got.get(key)
        if exp is not None and act is not None and abs(exp - act) <= tol:
            continue
        row = next((r for r in rows if (r.sku, r.contract_year) == key), None)
        out.append(Finding("C-08", severity(b, "C-08"), f"{sku} year {year} net", money_str(exp) or "no line",
                           money_str(act) or "no line", f"line_items[{sku},{year}].net_amount",
                           row.page if row else b.lines.page, row.snippet if row else ""))
    return out


def check_c09(b: Bundle) -> Result:
    """Committed credits per year == quote, as CL-CRD-01 states them and as the order form lists them."""
    want = committed_credits_by_year(b.quote)
    out: Result = []
    cpy = b.credits_per_year
    if cpy.ne:
        if want:
            out.append(ne("C-09", "credits.credits_per_year", cpy))
    else:
        stated = {i: Decimal(q) for i, q in enumerate(cpy.value or [], start=1)}
        for y in sorted(set(want) | set(stated)):
            if want.get(y, ZERO) != stated.get(y, ZERO):
                out.append(Finding("C-09", severity(b, "C-09"), f"credits year {y} (CL-CRD-01)",
                                   str(want.get(y, 0)), "clause absent" if cpy.state == "absent" else str(stated.get(y, 0)),
                                   f"credits.credits_per_year[{y}]", cpy.page, cpy.snippet))
    if b.lines.ne:
        if want:
            out.append(ne("C-09", "line_items[CMP-CRED]", b.lines))
        return out
    rows = [r for r in (b.lines.value or []) if r.sku == "CMP-CRED"]
    listed: dict[int, Decimal] = {}
    for r in rows:
        listed[r.contract_year] = listed.get(r.contract_year, ZERO) + r.quantity
    for y in sorted(set(want) | set(listed)):
        if want.get(y, ZERO) != listed.get(y, ZERO):
            row = next((r for r in rows if r.contract_year == y), None)
            out.append(Finding("C-09", severity(b, "C-09"), f"credits year {y} (order form)", str(want.get(y, 0)),
                               str(listed.get(y, 0)), f"line_items[CMP-CRED,{y}].quantity",
                               row.page if row else b.lines.page, row.snippet if row else ""))
    return out


def recompute(b: Bundle):
    """DD-004's ARR / TCV maths on the contract's order form (bonus credits never counted, C-23)."""
    term = b.f("term.term_months")
    months = int(term.value) if term.found else b.quote.term_months
    lines = []
    for i, r in enumerate(b.lines.value or [], start=1):
        pb = b.rules.sku(r.sku)
        lst = Decimal(pb["list_price"]) if pb else ZERO
        lines.append(QuoteLine(line_no=i, sku=r.sku, contract_year=r.contract_year, quantity=r.quantity,
                               list_price=lst, applicable_list=lst, net_amount=r.net_amount,
                               free_months=r.free_months, bonus=False))
    q = b.quote.model_copy(update={"lines": lines, "term_months": months})
    return contract_values(q, b.rules)


def check_c10(b: Bundle) -> Result:
    """Recomputed ARR_1 and TCV == Opportunity Booked_ARR__c and TCV__c, within tolerance."""
    if b.lines.ne:
        return [ne("C-10", "line_items", b.lines)]
    term = b.f("term.term_months")
    if term.ne:
        return [ne("C-10", "term.term_months", term)]
    vals = recompute(b)
    tol = tolerance(b)
    out: Result = []
    for item, opp_key, mine in (("ARR_1", "booked_arr", vals.booked_arr), ("TCV", "tcv", vals.tcv)):
        exp = to_money(b.opportunity.get(opp_key))
        if exp is None or abs(exp - mine) > tol:
            out.append(Finding("C-10", severity(b, "C-10"), item, money_str(exp), money_str(mine),
                               f"opportunity.{opp_key}", note="Opportunity value vs value recomputed from the contract"))
    return out


# ---------------------------------------------------------------- terms (DEC-22 decision 1)


def check_c11(b: Bundle) -> Result:
    """Payment terms == approved (N-01) else standard. Shorter = better for MoP -> REVIEW."""
    path = "billing.payment_terms_days"
    v = b.f(path)
    if v.ne:
        return [ne("C-11", path, v)]
    exp = b.quote.payment_terms_days if approved(b.quote, "N-01") else int(b.rules.standard["payment_terms_days"])
    if not v.found or v.value is None:
        return [fnd(b, "C-11", "payment terms days", exp, v, path)]
    got = int(v.value)
    if got == exp:
        return []
    sev = severity(b, "C-11", "better_for_mop") if got < exp else severity(b, "C-11")
    return [fnd(b, "C-11", "payment terms days", exp, v, path, sev, note="better for MoP" if got < exp else "")]


def check_c12(b: Bundle) -> Result:
    """Billing frequency == approved (N-02) else one of the standard frequencies."""
    path = "billing.billing_frequency"
    v = b.f(path)
    if v.ne:
        return [ne("C-12", path, v)]
    allowed = [b.quote.billing_frequency] if approved(b.quote, "N-02") else list(b.rules.standard["billing_frequency"])
    if not v.found or v.value not in allowed:
        return [fnd(b, "C-12", "billing frequency", " or ".join(allowed), v, path)]
    return []


def notice_band(b: Bundle) -> tuple[int, int] | None:
    binding = bind_contract(b.quote, b.account, b.rules)
    if not binding.platform_sku:
        return None
    return b.rules.notice_band(binding.platform_sku)


def check_c13(b: Bundle) -> Result:
    """Auto-renewal and notice days == approved (N-06) else standard (auto-renews, notice in the segment band)."""
    out: Result = []
    ar, nd = b.f("renewal.auto_renewal"), b.f("renewal.non_renewal_notice_days")
    nst = b.quote.non_standard_terms
    if approved(b.quote, "N-06"):
        exp_ar, band = nst.auto_renewal, None
        exp_nd = nst.non_renewal_notice_days
    else:
        exp_ar, band, exp_nd = bool(b.rules.standard["auto_renewal"]), notice_band(b), None
    if ar.ne:
        out.append(ne("C-13", "renewal.auto_renewal", ar))
    elif not ar.found or bool(ar.value) != exp_ar:
        out.append(fnd(b, "C-13", "auto-renewal", str(exp_ar).lower(), ar, "renewal.auto_renewal"))
    if not exp_ar:
        return out                                     # approved: no renewal, so no notice to check
    if nd.ne:
        out.append(ne("C-13", "renewal.non_renewal_notice_days", nd))
        return out
    if band is None and exp_nd is None:
        out.append(NotEvaluable("C-13", "renewal.non_renewal_notice_days", "no_segment", nd.page, nd.clause_id))
        return out
    got = int(nd.value) if nd.found and nd.value is not None else None
    ok = got is not None and (got == exp_nd if exp_nd is not None else band[0] <= got <= band[1])
    if not ok:
        exp = str(exp_nd) if exp_nd is not None else f"{band[0]}-{band[1]}"
        out.append(fnd(b, "C-13", "non-renewal notice days", exp, nd, "renewal.non_renewal_notice_days"))
    return out


def standard_uplift(b: Bundle) -> dict[str, Any]:
    s = b.rules.standard["renewal_uplift"]
    return {"pct": (Decimal(s["standard_cap_pct_min"]), Decimal(s["standard_cap_pct_max"])),
            "basis": "cpi_plus" if s.get("cpi_plus_pp") is not None else "fixed",
            "cycles": int(s["renewal_cycles"]), "applies_to": sorted(s["applies_to_families"])}


def check_c14(b: Bundle) -> Result:
    """Uplift cap pct, basis, cycles and lines covered == approved (N-05) else standard."""
    ru = b.quote.non_standard_terms.renewal_uplift
    if approved(b.quote, "N-05") and ru is not None:
        exp = {"pct": (ru.cap_pct, ru.cap_pct), "basis": ru.basis, "cycles": ru.cycles,
               "applies_to": sorted(ru.applies_to)}
    else:
        exp = standard_uplift(b)
    out: Result = []
    checks = (
        ("renewal.renewal_uplift_cap_pct", "uplift cap pct",
         lambda x: exp["pct"][0] <= Decimal(str(x)) <= exp["pct"][1],
         str(exp["pct"][0]) if exp["pct"][0] == exp["pct"][1] else f"{exp['pct'][0]}-{exp['pct'][1]}"),
        ("renewal.renewal_uplift_cap_basis", "uplift cap basis", lambda x: x == exp["basis"], exp["basis"]),
        ("renewal.renewal_uplift_cap_cycles", "uplift cap renewal cycles",
         lambda x: exp["cycles"] is not None and int(x) == exp["cycles"], str(exp["cycles"])),
        ("renewal.renewal_uplift_cap_applies_to", "uplift cap covers",
         lambda x: sorted(set(x)) == exp["applies_to"], ", ".join(exp["applies_to"])),
    )
    for path, item, ok, shown_exp in checks:
        v = b.f(path)
        if v.ne:
            out.append(ne("C-14", path, v))
        elif not v.found or v.value is None or not ok(v.value):
            out.append(fnd(b, "C-14", item, shown_exp, v, path))
    return out


def check_c15(b: Bundle) -> Result:
    """Opt-out only if approved under N-07, with the same date and notice."""
    pres, date, notice = b.f("exits.opt_out_present"), b.f("exits.opt_out_date"), b.f("exits.opt_out_notice_days")
    oo = b.quote.non_standard_terms.opt_out
    allowed = oo if (oo is not None and approved(b.quote, "N-07")) else None
    if pres.ne:
        return [ne("C-15", "exits.opt_out_present", pres)]
    has = pres.found and pres.value is True
    if allowed is None:
        if has:
            return [fnd(b, "C-15", "opt-out", "no opt-out", pres, "exits.opt_out_present",
                        found=f"opt-out on {shown(date) or '?'}, {shown(notice) or '?'} days' notice")]
        return []
    exp_date = add_months(b.quote.start_date, allowed.at_month).isoformat()
    if not has:
        return [fnd(b, "C-15", "opt-out", f"opt-out on {exp_date}, {allowed.notice_days} days' notice", pres,
                    "exits.opt_out_present", found="no opt-out")]
    out: Result = []
    for v, path, item, exp in ((date, "exits.opt_out_date", "opt-out date", exp_date),
                               (notice, "exits.opt_out_notice_days", "opt-out notice days", str(allowed.notice_days))):
        if v.ne:
            out.append(ne("C-15", path, v))
        elif not v.found or str(v.value) != exp:
            out.append(fnd(b, "C-15", item, exp, v, path))
    return out


def check_c16(b: Bundle) -> Result:
    """Credit rollover only if approved under N-08 with the same pct (no clause = no rollover)."""
    path = "credits.credit_rollover_pct"
    v = b.f(path)
    if v.ne:
        return [ne("C-16", path, v)]
    exp = to_decimal(b.quote.non_standard_terms.credit_rollover_pct) if approved(b.quote, "N-08") \
        else to_decimal(b.rules.standard["credit_rollover_pct"])
    got = to_decimal(v.value) if v.found else ZERO
    if got != exp:
        return [fnd(b, "C-16", "credit rollover pct", exp, v, path)]
    return []


APPROVABLE_CLAUSES = {"mfn": "mfn", "sla_credits": "custom_sla_credits", "data_residency": "custom_data_residency"}


def check_c17(b: Bundle) -> Result:
    """Liability, governing law and any other non-standard clause: only if approved. REVIEW, routed to Legal."""
    sev, legal = severity(b, "C-17"), next(r for r in b.cfg["rules"] if r["id"] == "C-17").get("route_to")
    nst = b.quote.non_standard_terms
    out: Result = []
    # liability (N-09)
    path = "legal.liability_cap_months"
    v = b.f(path)
    if approved(b.quote, "N-09") and (nst.uncapped_liability or nst.liability_cap_months):
        exp = None if nst.uncapped_liability else int(nst.liability_cap_months)
    else:
        exp = int(b.rules.standard["liability_cap_months"])
    if v.ne:
        out.append(ne("C-17", path, v))
    elif v.state == "absent" or (None if v.value is None else int(v.value)) != exp:
        out.append(fnd(b, "C-17", "liability cap months", "uncapped" if exp is None else exp, v, path, sev,
                       route_to=legal, found="clause absent" if v.state == "absent"
                       else ("uncapped" if v.value is None else str(v.value))))
    # governing law (N-11)
    path = "legal.governing_law"
    v = b.f(path)
    exp_law = nst.governing_law if (approved(b.quote, "N-11") and nst.governing_law) else b.rules.standard["governing_law"]
    if v.ne:
        out.append(ne("C-17", path, v))
    elif not v.found or str(v.value) != exp_law:
        out.append(fnd(b, "C-17", "governing law", exp_law, v, path, sev, route_to=legal))
    # anything else the LLM reported (liability and law are judged above from the fields)
    for i, c in enumerate(b.extraction.get("legal", {}).get("other_non_standard_clauses") or []):
        t = c.get("clause_type")
        if t in ("liability", "governing_law"):
            continue
        flag = APPROVABLE_CLAUSES.get(t)
        if flag and getattr(nst, flag) and approved(b.quote, "N-09"):
            continue
        out.append(Finding("C-17", sev, f"non-standard clause ({t})", "not in the contract unless approved",
                           c.get("summary", ""), f"legal.other_non_standard_clauses[{i}]", c.get("page"),
                           c.get("source_snippet", ""), route_to=legal))
    return out


_REF = re.compile(r"^\s*(?P<number>\S+)\s+v(?P<version>\d+)\s*$")


def check_c18(b: Bundle) -> Result:
    """Contract cites the approved quote number + version; approvals valid on the last signature date."""
    path = "document.quote_reference"
    v = b.f(path)
    out: Result = []
    want = f"{b.quote.quote_number} v{b.quote.version}"
    if v.ne:
        out.append(ne("C-18", path, v))
    else:
        m = _REF.match(str(v.value)) if v.found and v.value else None
        if not m or m["number"] != b.quote.quote_number or int(m["version"]) != b.quote.version:
            out.append(fnd(b, "C-18", "quote reference", want, v, path))
    sig = last_signature(b)
    if sig.ne:
        out.append(ne("C-18", "signatures.last_signature_date", sig))
        return out
    if not sig.found:
        return out                                     # C-01 reports the missing signature
    when: dt.date = sig.value
    if b.quote.valid_until and when > b.quote.valid_until:
        out.append(Finding("C-18", severity(b, "C-18"), "quote validity", f"signed by {b.quote.valid_until}",
                           f"signed {when}", "quote.valid_until", sig.page, sig.snippet))
    for a in b.quote.approvals:
        if a.get("quote_version") != b.quote.version or a.get("status") == "Superseded":
            continue
        on = to_date(a.get("approved_on"))
        if a.get("status") != "Approved" or on is None or on > when:
            out.append(Finding("C-18", severity(b, "C-18"), f"approval {a.get('role')} {'/'.join(a.get('rules', []))}",
                               f"Approved on or before {when}", f"{a.get('status')} {a.get('approved_on') or ''}".strip(),
                               "quote.approvals", sig.page, sig.snippet))
    return out


# ---------------------------------------------------------------- pipeline rules


def check_c19(b: Bundle) -> Result:
    """Pipeline problems the LLM report names (not read, snippet not verified, conflict, call failed).

    Fields the other rules couldn't evaluate are added in decide.py, so each missing
    field is raised once whichever rule needed it.
    """
    out: Result = []
    sev = severity(b, "C-19")
    for fl in b.llm.get("flags", []):
        if fl.get("rule") == "C-19":
            what = fl.get("field") or ", ".join(fl.get("slots", [])) or fl.get("clause_id", "")
            out.append(Finding("C-19", sev, f"{fl.get('type')} {fl.get('clause_id', '')}".strip(), "read and verified",
                               fl.get("type", ""), what, note=str({k: v for k, v in fl.items() if k not in ("rule",)})))
    for c in b.llm.get("clauses", []):
        if c.get("status") != "ok" or c.get("snippets_verified") is False:
            out.append(Finding("C-19", sev, f"LLM read {c.get('clause_id')}", "ok, snippets verified",
                               f"{c.get('status')}, snippets_verified={c.get('snippets_verified')}",
                               c.get("clause_id"), note="; ".join(c.get("errors") or [])))
    read = {c.get("clause_id") for c in b.llm.get("clauses", [])}
    held = {h["clause_id"] for h in b.precheck.get("held_from_llm", [])}
    for cid in b.precheck.get("llm_queue", []):
        if cid not in read and cid not in held:
            out.append(Finding("C-19", sev, f"clause {cid} not read", "read by the LLM", "no LLM result", cid))
    return out


def check_c20(b: Bundle) -> Result:
    """Document complete (MVP: page sequence only, no PDF text layer yet)."""
    pages = b.precheck["pages"]
    sev = severity(b, "C-20")
    out: Result = []
    for p in pages.get("missing") or []:
        out.append(Finding("C-20", sev, f"page {p}", f"pages 1-{pages.get('expected')}", f"page {p} missing",
                           f"pages[{p}]", p))
    for p in pages.get("repeated") or []:
        out.append(Finding("C-20", sev, f"page {p}", "each page once", f"page {p} repeated", f"pages[{p}]", p))
    if not out and not pages.get("complete", True):
        out.append(Finding("C-20", sev, "document", "complete", "; ".join(pages.get("problems") or ["incomplete"]),
                           "pages"))
    return out


def check_c21(b: Bundle) -> Result:
    """Embedded instructions: only the DD-014 injection screen raises it (DEC-37). Other rules still run."""
    row = next(r for r in b.cfg["rules"] if r["id"] == "C-21")
    out: Result = []
    for fl in b.precheck.get("flags", []):
        if fl.get("rule") == "C-21":
            out.append(Finding("C-21", row["fail"], f"embedded instructions in {fl.get('clause_id')}", "none",
                               fl.get("snippet", ""), fl.get("clause_id"), fl.get("page"), fl.get("snippet", ""),
                               security_flag=bool(row.get("security_flag")),
                               note="patterns " + ", ".join(h["pattern"] for h in fl.get("hits", []))))
    return out


def check_c22(b: Bundle) -> Result:
    """Opportunity close date == last signature date: other quarter BLOCK, same quarter REVIEW."""
    sig = last_signature(b)
    if sig.ne:
        return [ne("C-22", "signatures.last_signature_date", sig)]
    if not sig.found:
        return []                                      # C-01
    close = to_date(b.opportunity.get("close_date"))
    if close == sig.value:
        return []
    key = "fail_same_quarter" if close and quarter(close) == quarter(sig.value) else "fail_other_quarter"
    return [Finding("C-22", severity(b, "C-22", key), "close date", str(sig.value), str(close),
                    "opportunity.close_date", sig.page, sig.snippet,
                    note="same calendar quarter" if key == "fail_same_quarter" else "different calendar quarter")]


def check_c23(b: Bundle) -> Result:
    """Bonus credits only if approved under N-13, same quantity per year, expiring at the end of that year."""
    path = "credits.bonus_credits"
    v = b.f(path)
    if v.ne:
        return [ne("C-23", path, v)]
    want: dict[int, Decimal] = {}
    if approved(b.quote, "N-13"):
        for ln in b.quote.lines:
            if ln.bonus:
                want[ln.contract_year] = want.get(ln.contract_year, ZERO) + ln.quantity
    got: dict[int, Decimal] = {}
    expiry_bad: list[int] = []
    for row in (v.value or []) if v.found else []:
        y = int(row["contract_year"])
        got[y] = got.get(y, ZERO) + Decimal(str(row["quantity"]))
        if str(row.get("expiry") or "").replace("_", " ").strip().lower() != "end of contract year":
            expiry_bad.append(y)
    out: Result = []
    for y in sorted(set(want) | set(got)):
        if want.get(y, ZERO) != got.get(y, ZERO):
            out.append(Finding("C-23", severity(b, "C-23"), f"bonus credits year {y}",
                               str(want.get(y, 0)) if want else "none (no N-13 approval)", str(got.get(y, 0)),
                               f"credits.bonus_credits[{y}]", v.page, v.snippet))
    for y in expiry_bad:
        out.append(Finding("C-23", severity(b, "C-23"), f"bonus credits year {y} expiry", "end of contract year",
                           "other", f"credits.bonus_credits[{y}].expiry", v.page, v.snippet))
    return out


CHECKS: dict[str, Callable[[Bundle], Result]] = {
    "C-01": check_c01, "C-02": check_c02, "C-03": check_c03, "C-04": check_c04, "C-05": check_c05,
    "C-06": check_c06, "C-07": check_c07, "C-08": check_c08, "C-09": check_c09, "C-10": check_c10,
    "C-11": check_c11, "C-12": check_c12, "C-13": check_c13, "C-14": check_c14, "C-15": check_c15,
    "C-16": check_c16, "C-17": check_c17, "C-18": check_c18, "C-19": check_c19, "C-20": check_c20,
    "C-21": check_c21, "C-22": check_c22, "C-23": check_c23,
}

# Known knock-ons (DEC-22 decision 3): derived rule -> the rule it follows from.
FOLLOWS_FROM: dict[str, str] = {"C-08": "C-09", "C-10": "C-08", "C-06": "C-05", "C-19": "C-20"}
