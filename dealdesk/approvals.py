"""DD-004: approval router.

Detects non-standard terms N-01 to N-13, adds deal-size review (A-02, A-03)
and Deal Desk (A-04), and collects terms the policy doesn't allow. Every
threshold is read from the rules file. Price and discount approvals are owned
by CPQ upstream (DEC-15): no D-rule is routed here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .models import Quote
from .quote import Binding, ContractValues, committed_credits_by_year, pct_str
from .rules import Rules, find_band

UNCLASSIFIED = "unclassified"


@dataclass
class Routing:
    non_standard: list[tuple[str, str]] = field(default_factory=list)  # (rule, detail)
    not_allowed: list[tuple[str, str]] = field(default_factory=list)
    # role -> list of (rule, reason)
    by_role: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def route(self, roles: list[str] | tuple[str, ...], rule: str, reason: str) -> None:
        for role in roles:
            entries = self.by_role.setdefault(role, [])
            if (rule, reason) not in entries:
                entries.append((rule, reason))

    def flag(self, rule: str, detail: str, roles) -> None:
        self.non_standard.append((rule, detail))
        self.route(roles, rule, f"{rule}: {detail}")


def _thousands(x: Decimal) -> str:
    q = x.quantize(Decimal("0.01"))
    s = f"{q:,.2f}"
    return s[:-3] if s.endswith(".00") else s


def detect_non_standard(quote: Quote, rules: Rules, binding: Binding, values: ContractValues | None) -> Routing:
    r = Routing()
    st = rules.standard
    nst = quote.non_standard_terms

    # N-01 payment terms
    if quote.payment_terms_days != st["payment_terms_days"]:
        band = find_band(rules.n_bands("N-01"), Decimal(quote.payment_terms_days))
        if band is not None:
            r.flag("N-01", f"Net {quote.payment_terms_days}", band.approvers)

    # N-02 billing frequency
    n02 = rules.n_rules["N-02"]["values"]
    if quote.billing_frequency in n02:
        r.flag("N-02", f"{quote.billing_frequency} billing", n02[quote.billing_frequency])

    # N-03 term length
    n03 = rules.n_rules["N-03"]["rules"]
    max_term = rules.n_condition_number("N-03", 0)
    if Decimal(quote.term_months) > max_term:
        r.flag("N-03", f"{quote.term_months}-month term (> {max_term})", n03[0]["approvers"])
    coterm_expansion = (
        quote.deal_type == "expansion"
        and binding.contract is not None
        and quote.end_date == binding.contract.end_date
    )
    if quote.term_months not in st["term_months_allowed"] and not coterm_expansion:
        r.flag("N-03", f"{quote.term_months}-month term (standard {'/'.join(map(str, st['term_months_allowed']))})",
               n03[1]["approvers"])

    # N-04 step-up shape
    if values is not None and values.arr_schedule:
        n04 = rules.n_rules["N-04"]
        ratio_min = Decimal(n04["min_y1_arr_to_acv"])
        arr = values.arr_schedule
        if values.acv > 0 and arr[0] / values.acv < ratio_min:
            r.flag("N-04", f"ARR_1 {_thousands(arr[0])} is below {ratio_min} x ACV {_thousands(values.acv)}", n04["approvers"])
        if n04.get("no_step_downs") and any(arr[i] < arr[i - 1] for i in range(1, len(arr))):
            r.flag("N-04", "step-down in the ARR schedule", n04["approvers"])

    # N-05 renewal uplift cap. CPI is unknown at quote time, so the fixed cap % decides (DEC-24 decision 2).
    up = nst.renewal_uplift
    if up is not None:
        std = st["renewal_uplift"]
        appr = rules.n_rules["N-05"]["approvers"]
        if up.cap_pct is not None and up.cap_pct < Decimal(std["standard_cap_pct_min"]):
            basis = f" ({up.basis})" if up.basis else ""
            r.flag("N-05", f"uplift cap {pct_str(up.cap_pct)}%{basis} below {std['standard_cap_pct_min']}%", appr)
        if up.cycles != std["renewal_cycles"]:
            cycles = "every renewal" if up.cycles is None else f"{up.cycles} renewal cycles"
            r.flag("N-05", f"uplift cap applies to {cycles}", appr)
        excluded = set(std["excluded_families"]) | set(std["excluded_line_types"])
        hit = sorted(set(up.applies_to) & excluded)
        if hit:
            r.flag("N-05", f"uplift cap covers {', '.join(hit)}", appr)

    # N-06 auto-renewal and notice by segment
    appr06 = rules.n_rules["N-06"]["approvers"]
    if not nst.auto_renewal:
        r.flag("N-06", "auto-renewal removed", appr06)
    elif binding.platform_sku and nst.non_renewal_notice_days is not None:
        lo, hi = rules.notice_band(binding.platform_sku)
        d = nst.non_renewal_notice_days
        if d < lo or d > hi:
            r.flag("N-06", f"notice {d} days outside the {binding.segment} band {lo}-{hi}", appr06)

    # N-07 opt-out: one allowed shape, every other shape not allowed
    if nst.opt_out is not None:
        n07 = rules.n_rules["N-07"]
        shape = n07["allowed_shape"]
        o = nst.opt_out
        problems = []
        if shape.get("multi_year_only") and quote.term_months <= 12:
            problems.append("term is not multi-year")
        if shape.get("at_anniversary_only") and (o.at_month % 12 != 0 or not 0 < o.at_month < quote.term_months):
            problems.append(f"month {o.at_month} is not an anniversary inside the term")
        if o.notice_days < shape["min_notice_days"]:
            problems.append(f"notice {o.notice_days} days < {shape['min_notice_days']}")
        if problems:
            r.not_allowed.append(("N-07", f"opt-out at month {o.at_month}: " + "; ".join(problems)))
        else:
            r.flag("N-07", f"opt-out at month {o.at_month}, {o.notice_days} days notice", n07["approvers"])

    # N-08 credit rollover
    if nst.credit_rollover_pct > 0:
        n08 = rules.n_rules["N-08"]
        if nst.credit_rollover_pct > Decimal(str(n08["max_pct"])):
            r.not_allowed.append(("N-08", f"credit rollover {pct_str(nst.credit_rollover_pct)}% > {n08['max_pct']}%"))
        else:
            r.flag("N-08", f"credit rollover {pct_str(nst.credit_rollover_pct)}%", n08["approvers"])

    # N-09 legal terms
    appr09 = rules.n_rules["N-09"]["approvers"]
    if nst.liability_cap_months is not None and nst.liability_cap_months > st["liability_cap_months"]:
        r.flag("N-09", f"liability cap {nst.liability_cap_months} months", appr09)
    for flag_name, label in (("uncapped_liability", "uncapped liability"), ("mfn", "MFN clause"),
                             ("custom_sla_credits", "custom SLA credits"),
                             ("custom_data_residency", "custom data residency")):
        if getattr(nst, flag_name):
            r.flag("N-09", label, appr09)

    # N-10 currency
    if quote.currency != rules.currency:
        r.not_allowed.append(("N-10", f"currency {quote.currency} (only {rules.currency})"))

    # N-11 governing law
    if nst.governing_law and nst.governing_law != st["governing_law"]:
        r.flag("N-11", f"governing law {nst.governing_law}", rules.n_rules["N-11"]["approvers"])

    # N-12 delayed start
    max_delay = rules.n_condition_number("N-12")
    delay = (quote.start_date - quote.quote_date).days
    if Decimal(delay) > max_delay:
        r.flag("N-12", f"start {delay} days after the quote date", rules.n_rules["N-12"]["approvers"])

    # N-13 bonus credits: % of that contract year's committed credits; the highest year decides
    bonus_lines = [ln for ln in quote.lines if ln.bonus]
    if bonus_lines:
        n13 = rules.n_rules["N-13"]
        cond = n13["conditions"]
        committed = committed_credits_by_year(quote)
        bonus_by_year: dict[int, Decimal] = {}
        for ln in bonus_lines:
            bonus_by_year[ln.contract_year] = bonus_by_year.get(ln.contract_year, Decimal(0)) + ln.quantity
            terms = ln.bonus_terms or {}
            bad = [k for k in ("refundable", "cash_value") if terms.get(k, cond[k]) != cond[k]]
            if bad:
                r.not_allowed.append(("N-13", f"line {ln.line_no}: bonus credits {' and '.join(bad)}"))
        worst_year, worst_pct = None, Decimal(0)
        for y, b in sorted(bonus_by_year.items()):
            c = committed.get(y, Decimal(0))
            if c <= 0:
                r.not_allowed.append(("N-13", f"contract year {y}: bonus credits without committed credits"))
                continue
            p = b / c * 100
            if p > worst_pct:
                worst_year, worst_pct = y, p
        if worst_year is not None:
            band = find_band(rules.n_bands("N-13"), worst_pct)
            shown = pct_str(worst_pct.quantize(Decimal("0.01")))
            if band is not None and not band.allowed:
                r.not_allowed.append(("N-13", f"bonus credits {shown}% of committed in contract year {worst_year}"))
            elif band is not None:
                r.flag("N-13", f"bonus credits {shown}% of committed credits", band.approvers)

    # Terms the engine can't classify go to Legal, never ignored
    for key, val in nst.unclassified().items():
        r.non_standard.append((UNCLASSIFIED, f"{key}: {val}"))
        r.route(["Legal"], UNCLASSIFIED, f"unclassified term: {key}")

    return r


def add_deal_size_and_deal_desk(r: Routing, rules: Rules, values: ContractValues) -> None:
    """A-02 / A-03 on TCV, then A-04 Deal Desk on any N-rule or A-02 / A-03."""
    fired = sorted({rule for rule, _ in r.non_standard if rule.startswith("N-")})
    for rule_id in ("A-02", "A-03"):
        threshold = rules.tcv_threshold(rule_id)
        if values.tcv >= threshold:
            r.route(rules.a_approvers(rule_id), rule_id,
                    f"{rule_id}: TCV {_thousands(values.tcv)} ≥ {_thousands(threshold)}")
            fired.append(rule_id)
    if fired:
        r.route(rules.a_approvers("A-04"), "A-04", f"A-04: {', '.join(fired)} triggered")


def _rule_sort_key(rule: str) -> tuple[int, str]:
    order = {"N": 0, "A": 1}
    return (order.get(rule[:1], 2), rule)


def approver_list(r: Routing, rules: Rules) -> list[dict]:
    """One entry per role, fixed role order, each with every rule and reason."""
    out = []
    for role in rules.role_order + sorted(set(r.by_role) - set(rules.role_order)):
        entries = r.by_role.get(role)
        if not entries:
            continue
        rule_ids = sorted({rule for rule, _ in entries}, key=_rule_sort_key)
        reasons = [reason for _, reason in sorted(entries, key=lambda e: _rule_sort_key(e[0]))]
        out.append({"role": role, "rules": rule_ids, "reasons": reasons})
    return out
