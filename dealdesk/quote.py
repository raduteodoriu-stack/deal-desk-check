"""DD-004: contract values and quote validation (Q-rules).

Contract years, applicable list (credit tier, academic), line checks (Q-11,
Q-12), ARR_y schedule, booked ARR, step-ups, ACV, TCV and concessions, plus
the Q-01 to Q-10 validation. Definitions follow the rules file (v1.4):

- ARR_y: net recurring in contract year y at run-rate; partial years
  annualised x 12 / months; free months and bonus credits don't reduce it.
- ACV: recurring actually invoiced over the term / term years.
- TCV: recurring actually invoiced + one-off. Overage (usage) excluded.
- Concession value: free months at run-rate + bonus credits at applicable list.
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .models import Account, AccountContract, Quote, QuoteLine
from .rules import Rules

CENT = Decimal("0.01")
ZERO = Decimal("0")
TWELVE = Decimal("12")


def cents(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def money(x: Decimal | None) -> str | None:
    return None if x is None else str(cents(x))


def pct_str(x: Decimal) -> str:
    """Percent as a plain string: 15 -> '15', 4.5 -> '4.5'."""
    s = format(x.normalize(), "f")
    return s


def add_months(d: dt.date, months: int) -> dt.date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return dt.date(year, month, day)


# ---- contract years -----------------------------------------------------------

def contract_year_months(term_months: int) -> list[int]:
    """Months in each contract year; the last one is partial when the term isn't whole years."""
    full, rest = divmod(term_months, 12)
    return [12] * full + ([rest] if rest else [])


# ---- segment and the amended / renewed contract ------------------------------------

@dataclass
class Binding:
    """What the quote is bound to: its own platform SKU or the referenced contract."""

    platform_sku: str | None = None
    segment: str | None = None
    contract: AccountContract | None = None
    problems: list[str] = field(default_factory=list)  # Q-10 reasons


def platform_skus_on_quote(quote: Quote, rules: Rules) -> list[str]:
    base = rules.platform_segments()
    return sorted({ln.sku for ln in quote.lines if ln.sku in base})


def bind_contract(quote: Quote, account: Account, rules: Rules) -> Binding:
    """Q-10 and segment. Binds only to the contract named in amended_contract_ref;
    never searches the account for 'the active contract'."""
    segments = rules.platform_segments()
    b = Binding()
    own = platform_skus_on_quote(quote, rules)
    if len(own) > 1:
        b.problems.append(f"more than one platform SKU on the quote: {', '.join(own)}")
        return b

    ref = quote.amended_contract_ref
    if ref:
        contract = next((c for c in account.contracts if c.contract_ref == ref), None)
        if contract is None:
            b.problems.append(f"amended_contract_ref {ref} is not a contract of account {account.account_ref}")
        elif contract.account_ref and contract.account_ref != account.account_ref:
            b.problems.append(f"amended_contract_ref {ref} belongs to account {contract.account_ref}")
        elif contract.status != "Active" or not (contract.start_date <= quote.start_date <= contract.end_date):
            b.problems.append(
                f"amended_contract_ref {ref} is not active on the start date {quote.start_date} "
                f"(status {contract.status}, {contract.start_date} to {contract.end_date})"
            )
        elif contract.platform_sku not in segments:
            b.problems.append(f"amended_contract_ref {ref} has no single platform SKU")
        else:
            b.contract = contract

    if own:
        b.platform_sku = own[0]
    elif quote.deal_type == "new":
        b.problems.append("new business needs exactly one platform SKU; none on the quote")
    elif not ref:
        b.problems.append(
            f"{quote.deal_type} quote has no platform line and no amended_contract_ref; "
            "the engine never picks a contract from the account"
        )
    elif b.contract is not None:
        b.platform_sku = b.contract.platform_sku

    if b.platform_sku:
        b.segment = segments[b.platform_sku]
    return b


# ---- applicable list and line checks ---------------------------------------------

def committed_credits_by_year(quote: Quote) -> dict[int, Decimal]:
    out: dict[int, Decimal] = {}
    for ln in quote.lines:
        if ln.sku == "CMP-CRED" and not ln.bonus:
            out[ln.contract_year] = out.get(ln.contract_year, ZERO) + ln.quantity
    return out


def expected_applicable_list(line: QuoteLine, quote: Quote, account: Account, rules: Rules) -> Decimal | None:
    """Applicable list for a line: credit tier for credits (P-06), academic factor (P-12)
    for eligible families on a verified account, else the price-book list."""
    pb = rules.sku(line.sku)
    if pb is None:
        return None
    lst = Decimal(pb["list_price"])
    if pb["family"] == "credits" and pb["line_type"] == "recurring":
        qty = committed_credits_by_year(quote).get(line.contract_year, ZERO)
        return cents(lst * (1 - rules.credit_tier_pct(qty) / 100)) if qty else lst
    if account.academic_verified and pb.get("academic_eligible") and pb["family"] in rules.academic_families:
        return cents(lst * rules.academic_factor)
    return lst


def line_expected_net(line: QuoteLine) -> Decimal:
    return cents(line.applicable_list * line.quantity * (1 - line.discount_pct / 100))


# ---- validation -----------------------------------------------------------------

@dataclass
class Validation:
    blocking: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[tuple[str, str]] = field(default_factory=list)
    discount_checks: list[dict] = field(default_factory=list)

    def add(self, rules: Rules, rule: str, message: str) -> None:
        if rules.q_severity(rule) == "block":
            self.blocking.append((rule, message))
        else:
            self.warnings.append((rule, message))


def validate(quote: Quote, account: Account, rules: Rules, binding: Binding) -> Validation:
    v = Validation()

    # Q-01 dates
    expected_end = add_months(quote.start_date, quote.term_months) - dt.timedelta(days=1)
    if quote.start_date < quote.quote_date:
        v.add(rules, "Q-01", f"start date {quote.start_date} is before the quote date {quote.quote_date}")
    if quote.end_date != expected_end:
        v.add(rules, "Q-01", f"end date {quote.end_date} should be {expected_end} (start + {quote.term_months} months - 1 day)")

    # Q-06 account data
    missing = []
    if not (account.legal_name or "").strip():
        missing.append("legal name")
    if not (account.vat_id or "").strip():
        missing.append("VAT ID")
    bc = account.billing_contact
    if bc is None or not (bc.name or "").strip() or not (bc.email or "").strip():
        missing.append("billing contact")
    if missing:
        v.add(rules, "Q-06", f"account {account.account_ref} is missing: {', '.join(missing)}")

    # Q-10 one platform SKU / contract binding
    for problem in binding.problems:
        v.add(rules, "Q-10", problem)

    # Q-07 co-term for expansions, against the referenced contract only
    if quote.deal_type == "expansion":
        if binding.contract is not None:
            if quote.end_date != binding.contract.end_date:
                v.add(rules, "Q-07", f"end date {quote.end_date} does not co-term with {binding.contract.contract_ref} "
                                     f"(ends {binding.contract.end_date})")
        elif not quote.amended_contract_ref and binding.platform_sku:
            # Q-10 is satisfied by the quote's own platform line, but there is no contract to co-term against
            v.add(rules, "Q-07", "expansion has no amended_contract_ref, so co-terming can't be checked")

    # line-level checks
    by_year_users: dict[int, Decimal] = {}
    has_plt_pro = {ln.contract_year for ln in quote.lines if ln.sku == "PLT-PRO"}
    platform_on_deal = binding.platform_sku
    for ln in quote.lines:
        pb = rules.sku(ln.sku)
        if pb is None:
            v.add(rules, "Q-02", f"line {ln.line_no}: SKU {ln.sku} is not in the price book (counted at stated net as one-off)")
        else:
            if Decimal(pb["list_price"]) != ln.list_price:
                v.add(rules, "Q-02", f"line {ln.line_no} {ln.sku}: list price {ln.list_price} differs from price book {pb['list_price']}")
            exp_al = expected_applicable_list(ln, quote, account, rules)
            academic_price = cents(Decimal(pb["list_price"]) * rules.academic_factor)
            academic_family = pb.get("academic_eligible") and pb["family"] in rules.academic_families
            if academic_family and not account.academic_verified and ln.applicable_list == academic_price != Decimal(pb["list_price"]):
                v.add(rules, "Q-08", f"line {ln.line_no} {ln.sku}: academic price {ln.applicable_list} but account is not academic-verified")
            elif exp_al is not None and ln.applicable_list != exp_al:
                v.add(rules, "Q-02", f"line {ln.line_no} {ln.sku}: applicable list {ln.applicable_list} differs from expected {exp_al}")
            # Q-04 bundling: a line that requires certain platform SKUs sits on a deal with another platform
            req = pb.get("requires")
            if req and pb["family"] == "support" and platform_on_deal and platform_on_deal not in req:
                v.add(rules, "Q-04", f"line {ln.line_no} {ln.sku} is not sold with {platform_on_deal}")
            # Q-09 overage quoted as a quantity
            if pb.get("quotable") is False and ln.quantity:
                v.add(rules, "Q-09", f"line {ln.line_no} {ln.sku} is quoted as a quantity; excluded from ARR and TCV")
            if ln.sku == "PLT-PRO-USER":
                by_year_users[ln.contract_year] = by_year_users.get(ln.contract_year, ZERO) + ln.quantity

        # Q-11 line arithmetic and Q-12 discount provenance (warnings, never approvals)
        expected = line_expected_net(ln)
        diff = cents(ln.net_amount - expected)
        line_warn = []
        if abs(diff) > rules.q11_tolerance:
            line_warn.append("Q-11")
            v.add(rules, "Q-11", f"line {ln.line_no} {ln.sku}: stated net {cents(ln.net_amount)} vs expected {expected} (difference {diff})")
        if ln.discount_pct > 0 and any(not getattr(ln, f) for f in rules.q12_fields):
            gaps = [f for f in rules.q12_fields if not getattr(ln, f)]
            line_warn.append("Q-12")
            v.add(rules, "Q-12", f"line {ln.line_no} {ln.sku}: {pct_str(ln.discount_pct)}% discount has no {' / '.join(gaps)}")
        if ln.discount_pct > 0 or line_warn:
            v.discount_checks.append({
                "line": ln.line_no, "sku": ln.sku, "contract_year": ln.contract_year,
                "discount_pct": pct_str(ln.discount_pct),
                "expected_net": money(expected), "stated_net": money(ln.net_amount), "difference": money(diff),
                "discount_approved_by": ln.discount_approved_by, "cpq_approval_ref": ln.cpq_approval_ref,
                "warnings": line_warn,
            })

    # Q-03 Pro user limit per contract year
    pro = rules.sku("PLT-PRO")
    if pro:
        for year in sorted(has_plt_pro):
            total = Decimal(pro["included_users"]) + by_year_users.get(year, ZERO)
            if total > Decimal(pro["max_total_users"]):
                v.add(rules, "Q-03", f"contract year {year}: {total} Pro users exceeds {pro['max_total_users']}")

    # Q-05 credit minimum per contract year
    cred = rules.sku("CMP-CRED")
    if cred:
        for year, qty in sorted(committed_credits_by_year(quote).items()):
            if qty < Decimal(cred["min_qty_per_year"]):
                v.add(rules, "Q-05", f"contract year {year}: {qty} committed credits is below {cred['min_qty_per_year']}")

    return v


# ---- contract values --------------------------------------------------------------

@dataclass
class ContractValues:
    arr_schedule: list[Decimal]
    booked_arr: Decimal
    step_ups: list[Decimal]
    acv: Decimal
    tcv: Decimal
    concession_value: Decimal
    concessions: list[dict]
    invoiced_recurring: Decimal


def line_kind(ln: QuoteLine, rules: Rules) -> str:
    """recurring | one_off | usage | bonus. Unknown SKUs count as one-off at stated net (Q-02 warns)."""
    if ln.bonus:
        return "bonus"
    pb = rules.sku(ln.sku)
    if pb is None:
        return "one_off"
    lt = pb["line_type"]
    defs = rules.raw.get("definitions", {})
    if lt in defs.get("excluded_line_types", ["usage"]):
        return "usage"
    if lt in defs.get("one_off_line_types", ["one_off"]):
        return "one_off"
    return "recurring"


def contract_values(quote: Quote, rules: Rules) -> ContractValues:
    months = contract_year_months(quote.term_months)
    years = len(months)
    run_rate = [ZERO] * years
    invoiced_recurring = ZERO
    one_off = ZERO
    concessions: list[dict] = []
    committed = committed_credits_by_year(quote)

    for ln in quote.lines:
        kind = line_kind(ln, rules)
        net = cents(ln.net_amount)
        y = ln.contract_year
        m_in_year = months[y - 1] if 1 <= y <= years else 12
        if kind == "recurring":
            if 1 <= y <= years:
                run_rate[y - 1] += net
            billed = Decimal(m_in_year - ln.free_months)
            invoiced_recurring += cents(net * billed / Decimal(m_in_year))
            if ln.free_months:
                value = cents(net * Decimal(ln.free_months) / Decimal(m_in_year))
                concessions.append({
                    "type": "free_months", "line": ln.line_no, "sku": ln.sku, "contract_year": y,
                    "value": money(value), "detail": f"{ln.free_months} free month(s) at run-rate {net}",
                })
        elif kind == "one_off":
            one_off += net
        elif kind == "bonus":
            # valued at the applicable list of that year's credit tier
            pb = rules.sku(ln.sku)
            lst = Decimal(pb["list_price"]) if pb else ln.applicable_list
            unit = cents(lst * (1 - rules.credit_tier_pct(committed.get(y, ZERO)) / 100)) if committed.get(y) else lst
            value = cents(ln.quantity * unit)
            concessions.append({
                "type": "bonus_credits", "line": ln.line_no, "sku": ln.sku, "contract_year": y,
                "value": money(value), "detail": f"{ln.quantity} bonus credits at {unit}",
            })
        # usage: excluded from ARR, ACV and TCV

    arr = [cents(rr * TWELVE / Decimal(m)) for rr, m in zip(run_rate, months)]
    step_ups = [arr[i] - arr[i - 1] for i in range(1, years)]
    term_years = Decimal(quote.term_months) / TWELVE
    acv = cents(invoiced_recurring / term_years)
    tcv = invoiced_recurring + one_off
    concession_value = sum((Decimal(c["value"]) for c in concessions), ZERO)
    return ContractValues(
        arr_schedule=arr,
        booked_arr=arr[0] if arr else ZERO,
        step_ups=step_ups,
        acv=acv,
        tcv=tcv,
        concession_value=concession_value,
        concessions=concessions,
        invoiced_recurring=invoiced_recurring,
    )
