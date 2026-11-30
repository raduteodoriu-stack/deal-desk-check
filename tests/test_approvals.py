"""DD-004: boundary tests per rule, both sides of every threshold.

Each test starts from a clean, standard quote (no approvers) and changes one
term. Expected values are the thresholds in rules v1.4, written here by hand.
"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from dealdesk.review import format_approvers, load_case, review_quote
from dealdesk.rules import load_rules

ROOT = Path(__file__).resolve().parents[1]
RULES = load_rules(ROOT / "rules" / "deal_desk_rules_v1.4.json", expected_version="1.4")
QT01 = load_case(ROOT / "tests" / "quotes" / "QT-01.json")


def _line(no, sku, year, qty, lst, net, al=None, **kw):
    base = {"line_no": no, "sku": sku, "contract_year": year, "quantity": qty, "list_price": lst,
            "applicable_list": al or lst, "discount_pct": "0", "net_amount": net,
            "discount_approved_by": None, "cpq_approval_ref": None, "free_months": 0, "bonus": False}
    base.update(kw)
    return base


def clean(segment: str = "pro", years: int = 1):
    """A standard quote with no approvers: Net 30, annual, 60 days notice, cap 6% CPI+2, Spain."""
    q = copy.deepcopy(QT01.quote)
    a = copy.deepcopy(QT01.account)
    q["payment_terms_days"] = 30
    q["term_months"] = 12 * years
    q["end_date"] = {1: "2028-01-31", 2: "2029-01-31", 3: "2030-01-31"}[years]
    sku, price = ("PLT-PRO", "12000.00") if segment == "pro" else ("PLT-ENT-CLD", "60000.00")
    q["lines"] = []
    for y in range(1, years + 1):
        q["lines"].append(_line(2 * y - 1, sku, y, 1, price, price))
        q["lines"].append(_line(2 * y, "CMP-CRED", y, 10000, "1.00", "10000.00"))
    return q, a


def run(q, a):
    return review_quote(q, a, RULES)


def roles(r) -> str:
    return format_approvers(r)


def rules_fired(r) -> set[str]:
    return {t.rule for t in r.non_standard_terms}


def test_clean_quotes_need_no_approval():
    for seg in ("pro", "ent"):
        for years in (1, 2, 3):
            r = run(*clean(seg, years))
            assert r.valid and roles(r) == "none" and r.warnings == [], (seg, years, r.warnings)


# ---- N-01 payment terms: Net 30 / 31 / 60 / 61 -------------------------------------------

@pytest.mark.parametrize("days,expected", [
    (30, "none"),
    (31, "Deal Desk [A-04] | Finance [N-01]"),
    (60, "Deal Desk [A-04] | Finance [N-01]"),
    (61, "Deal Desk [A-04] | CFO [N-01]"),
])
def test_n01_payment_terms(days, expected):
    q, a = clean()
    q["payment_terms_days"] = days
    assert roles(run(q, a)) == expected


# ---- N-02 billing frequency ---------------------------------------------------------------

@pytest.mark.parametrize("freq,expected", [
    ("annual_in_advance", "none"),
    ("multi_year_upfront", "none"),
    ("quarterly", "Deal Desk [A-04] | Finance [N-02]"),
    ("monthly", "Deal Desk [A-04] | CFO [N-02]"),
])
def test_n02_billing_frequency(freq, expected):
    q, a = clean()
    q["billing_frequency"] = freq
    assert roles(run(q, a)) == expected


# ---- N-03 term: 36 / 37 months, non-standard length, co-termed expansion -----------------------

def _term(q, months, end):
    q["term_months"], q["end_date"] = months, end
    return q


def test_n03_36_months_standard():
    q, a = clean(years=3)
    assert roles(run(q, a)) == "none"


def test_n03_above_36_months_cfo_and_deal_desk():
    q, a = clean(years=3)
    _term(q, 39, "2030-04-30")  # contract year 4 = 3 months, priced as 0.25 of a year
    q["lines"] += [_line(7, "PLT-PRO", 4, 0.25, "12000.00", "3000.00"),
                   _line(8, "CMP-CRED", 4, 10000, "1.00", "10000.00")]
    assert roles(run(q, a)) == "Deal Desk [N-03 A-04] | CFO [N-03]"


def test_n03_18_months_deal_desk_only():
    q, a = clean(years=1)
    _term(q, 18, "2028-07-31")  # contract year 2 = 6 months
    q["lines"] += [_line(3, "PLT-PRO", 2, 0.5, "12000.00", "6000.00"),
                   _line(4, "CMP-CRED", 2, 10000, "1.00", "10000.00")]
    assert roles(run(q, a)) == "Deal Desk [N-03 A-04]"


def test_n03_coterm_expansion_is_standard():
    """A 7-month expansion that co-terms with the referenced contract is not N-03."""
    q, a = clean("ent")
    q["deal_type"], q["amended_contract_ref"] = "expansion", "CT-X"
    q["lines"] = [_line(1, "CMP-CRED", 1, 10000, "1.00", "10000.00")]
    _term(q, 7, "2027-08-31")
    a["contracts"] = [{"contract_ref": "CT-X", "platform_sku": "PLT-ENT-CLD", "start_date": "2026-09-01",
                       "end_date": "2027-08-31", "status": "Active"}]
    r = run(q, a)
    assert r.valid and "N-03" not in rules_fired(r)


# ---- N-04 step-up shape: ARR_1 / ACV 0.60 boundary, step-down -------------------------------------

def _two_year_arr(y1: str, y2: str):
    q, a = clean("ent", years=2)
    q["lines"] = [_line(1, "PLT-ENT-CLD", 1, 1, "60000.00", y1, al="60000.00"),
                  _line(2, "PLT-ENT-CLD", 2, 1, "60000.00", y2, al="60000.00")]
    for ln in q["lines"]:  # keep Q-11 quiet: price the line at its own net
        ln["applicable_list"] = ln["net_amount"]
    q["lines"][0]["list_price"] = q["lines"][1]["list_price"] = "60000.00"
    return q, a


def test_n04_ratio_at_threshold_passes():
    q, a = _two_year_arr("45000.00", "75000.00")  # 45,000 / 60,000 = 0.75
    assert "N-04" not in rules_fired(run(q, a))
    q, a = _two_year_arr("30000.00", "70000.00")  # 30,000 / 50,000 = 0.60 exactly
    assert "N-04" not in rules_fired(run(q, a))


def test_n04_ratio_below_threshold_cfo():
    q, a = _two_year_arr("29999.00", "70001.00")  # 29,999 / 50,000 = 0.59998
    r = run(q, a)
    assert "N-04" in rules_fired(r)
    assert "CFO [N-04]" in roles(r)


def test_n04_step_down_cfo():
    q, a = _two_year_arr("60000.00", "55000.00")
    r = run(q, a)
    assert "N-04" in rules_fired(r) and "CFO [N-04]" in roles(r)


# ---- N-05 uplift cap: 4.99 / 5, CPI + 2 case, cycles, credits ------------------------------------

def _uplift(**kw):
    q, a = clean()
    q["non_standard_terms"]["renewal_uplift"].update(kw)
    return run(q, a)


def test_n05_cap_5_standard():
    assert roles(_uplift(cap_pct="5", basis="fixed", cpi_plus_pp=None)) == "none"


def test_n05_cap_4_99_deal_desk_and_finance():
    assert roles(_uplift(cap_pct="4.99", basis="fixed", cpi_plus_pp=None)) == "Deal Desk [N-05 A-04] | Finance [N-05]"


def test_n05_cpi_plus_2_with_fixed_cap_below_5():
    """CPI is unknown at quote time, so the fixed 4% decides (DEC-24 decision 2), as in DL-03."""
    assert roles(_uplift(cap_pct="4", basis="cpi_plus", cpi_plus_pp="2")) == "Deal Desk [N-05 A-04] | Finance [N-05]"


def test_n05_zero_price_hold():
    assert "N-05" in rules_fired(_uplift(cap_pct="0", basis="fixed", cpi_plus_pp=None))


@pytest.mark.parametrize("cycles,fires", [(1, False), (2, True), (None, True)])
def test_n05_renewal_cycles(cycles, fires):
    assert ("N-05" in rules_fired(_uplift(cycles=cycles))) is fires


def test_n05_cap_on_credits():
    r = _uplift(applies_to=["platform", "support", "credits"])
    assert "N-05" in rules_fired(r)


# ---- N-06 notice by segment: Pro 29/30/60/61, Enterprise 59/60/90/91, auto-renewal off -----------------

@pytest.mark.parametrize("segment,days,fires", [
    ("pro", 29, True), ("pro", 30, False), ("pro", 60, False), ("pro", 61, True),
    ("ent", 59, True), ("ent", 60, False), ("ent", 90, False), ("ent", 91, True),
])
def test_n06_notice_band(segment, days, fires):
    q, a = clean(segment)
    q["non_standard_terms"]["non_renewal_notice_days"] = days
    r = run(q, a)
    assert ("N-06" in rules_fired(r)) is fires
    if fires:
        assert roles(r) == "Deal Desk [N-06 A-04]"


def test_n06_auto_renewal_removed():
    q, a = clean()
    q["non_standard_terms"]["auto_renewal"] = False
    assert roles(run(q, a)) == "Deal Desk [N-06 A-04]"


# ---- N-07 opt-out: allowed shape vs every other shape ---------------------------------------------

@pytest.mark.parametrize("years,month,notice,allowed", [
    (3, 24, 90, True), (3, 12, 90, True),
    (3, 24, 89, False),        # notice below 90
    (3, 18, 90, False),        # not at an anniversary
    (3, 36, 90, False),        # at the end of the term is not an opt-out
    (1, 6, 90, False),         # not multi-year (QT-03)
])
def test_n07_opt_out(years, month, notice, allowed):
    q, a = clean(years=years)
    q["non_standard_terms"]["opt_out"] = {"at_month": month, "notice_days": notice}
    r = run(q, a)
    if allowed:
        assert r.valid and roles(r) == "Deal Desk [A-04] | CFO [N-07] | Legal [N-07]"
    else:
        assert not r.valid and [b.rule for b in r.blocking] == ["N-07"]
        assert roles(r) == "none (not routed)"


# ---- N-08 rollover: 0 / 25 / 25.01 ---------------------------------------------------------------

@pytest.mark.parametrize("pct,valid,expected", [
    ("0", True, "none"),
    ("25", True, "Deal Desk [A-04] | Finance [N-08]"),
    ("25.01", False, "none (not routed)"),
])
def test_n08_rollover(pct, valid, expected):
    q, a = clean()
    q["non_standard_terms"]["credit_rollover_pct"] = pct
    r = run(q, a)
    assert r.valid is valid and roles(r) == expected


# ---- N-09 legal terms: liability 12 / 13 months and each flag ----------------------------------------

def test_n09_liability_cap_12_standard_13_legal():
    q, a = clean()
    q["non_standard_terms"]["liability_cap_months"] = 12
    assert roles(run(q, a)) == "none"
    q["non_standard_terms"]["liability_cap_months"] = 13
    assert roles(run(q, a)) == "Deal Desk [A-04] | Legal [N-09]"


@pytest.mark.parametrize("flag", ["uncapped_liability", "mfn", "custom_sla_credits", "custom_data_residency"])
def test_n09_flags(flag):
    q, a = clean()
    q["non_standard_terms"][flag] = True
    assert roles(run(q, a)) == "Deal Desk [A-04] | Legal [N-09]"


def test_n09_two_triggers_one_legal_entry():
    q, a = clean()
    q["non_standard_terms"].update(mfn=True, uncapped_liability=True)
    r = run(q, a)
    legal = [x for x in r.approvers if x.role == "Legal"]
    assert len(legal) == 1 and legal[0].rules == ["N-09"] and len(legal[0].reasons) == 2


# ---- N-10 currency, N-11 law -------------------------------------------------------------------

def test_n10_non_eur_not_allowed():
    q, a = clean()
    q["currency"] = "GBP"
    r = run(q, a)
    assert not r.valid and [n.rule for n in r.not_allowed] == ["N-10"]


@pytest.mark.parametrize("law,expected", [("Spain", "none"), ("Portugal", "Deal Desk [A-04] | Legal [N-11]")])
def test_n11_governing_law(law, expected):
    q, a = clean()
    q["non_standard_terms"]["governing_law"] = law
    assert roles(run(q, a)) == expected


# ---- N-12 delayed start: 90 / 91 days ----------------------------------------------------------------

@pytest.mark.parametrize("start,end,fires", [
    ("2027-04-18", "2028-04-17", False),  # quote 2027-01-18 + 90 days
    ("2027-04-19", "2028-04-18", True),   # + 91 days
])
def test_n12_delayed_start(start, end, fires):
    q, a = clean()
    q["start_date"], q["end_date"] = start, end
    r = run(q, a)
    assert ("N-12" in rules_fired(r)) is fires
    if fires:
        assert roles(r) == "Deal Desk [N-12 A-04]"


# ---- N-13 bonus credits: 5 / 5.01 / 10 / 10.01 %, cash value --------------------------------------------

def _bonus(qty, **terms):
    q, a = clean()
    q["lines"][1].update(quantity=100000, applicable_list="0.95", net_amount="95000.00")
    q["lines"].append(_line(3, "CMP-CRED", 1, qty, "1.00", "0.00", al="0.95", discount_pct="100",
                            discount_approved_by="Deal Desk", cpq_approval_ref="N13-T", bonus=True,
                            bonus_terms={"expiry": "end of contract year", "refundable": False,
                                         "cash_value": False, **terms}))
    return run(q, a)


@pytest.mark.parametrize("qty,valid,expected", [
    (5000, True, "Deal Desk [N-13 A-04]"),
    (5010, True, "Deal Desk [N-13 A-04] | Finance [N-13]"),
    (10000, True, "Deal Desk [N-13 A-04] | Finance [N-13]"),
    (10010, False, "none (not routed)"),
])
def test_n13_bonus_bands(qty, valid, expected):
    r = _bonus(qty)
    assert r.valid is valid and roles(r) == expected


def test_n13_bonus_with_cash_value_not_allowed():
    r = _bonus(1000, cash_value=True)
    assert not r.valid and [n.rule for n in r.not_allowed] == ["N-13"]


# ---- A-02 / A-03 / A-04 on TCV: 249,999.99 / 250,000 / 499,999.99 / 500,000 ---------------------------

def _tcv(total: str):
    q, a = clean("ent")
    q["lines"].append(_line(3, "SVC-PS", 1, 1, total, total))
    q["lines"][2]["net_amount"] = q["lines"][2]["applicable_list"] = q["lines"][2]["list_price"] = total
    return q, a


@pytest.mark.parametrize("tcv,expected", [
    ("249999.99", "none"),
    ("250000.00", "Deal Desk [A-04] | CRO [A-02]"),
    ("499999.99", "Deal Desk [A-04] | CRO [A-02]"),
    ("500000.00", "Deal Desk [A-04] | CFO [A-03] | CRO [A-02]"),
])
def test_deal_size_thresholds(tcv, expected):
    # Enterprise platform 60,000 + credits 10,000 = 70,000; services line makes up the rest
    from decimal import Decimal
    extra = str(Decimal(tcv) - Decimal("70000.00"))
    q, a = _tcv(extra)
    r = run(q, a)
    assert r.tcv == tcv and roles(r) == expected


def test_a04_lists_every_trigger_once():
    q, a = clean("ent", years=3)
    q["payment_terms_days"] = 45
    q["billing_frequency"] = "quarterly"
    r = run(q, a)
    dd = r.approvers[0]
    assert dd.role == "Deal Desk" and dd.rules == ["A-04"] and dd.reasons == ["A-04: N-01, N-02 triggered"]
    fin = r.approvers[1]
    assert fin.role == "Finance" and fin.rules == ["N-01", "N-02"]


def test_approvers_in_fixed_role_order():
    q, a = clean("ent", years=3)
    q["non_standard_terms"].update(governing_law="France", mfn=True)  # Legal
    q["billing_frequency"] = "monthly"                               # CFO
    q["payment_terms_days"] = 45                                     # Finance
    q["lines"].append(_line(7, "SVC-PS", 1, 1, "300000.00", "300000.00"))  # CRO
    r = run(q, a)
    assert [x.role for x in r.approvers] == ["Deal Desk", "Finance", "CFO", "CRO", "Legal"]
    assert all(x.reasons for x in r.approvers)


# ---- Q-rules: severity from the rules file -------------------------------------------------------

def _blocked_by(r) -> list[str]:
    return sorted({b.rule for b in r.blocking})


def test_q01_dates_block():
    q, a = clean()
    q["end_date"] = "2028-02-01"
    r = run(q, a)
    assert _blocked_by(r) == ["Q-01"] and roles(r) == "none (not routed)"
    q, a = clean()
    q["start_date"] = "2027-01-17"  # before the quote date
    q["end_date"] = "2028-01-16"
    assert _blocked_by(run(q, a)) == ["Q-01"]


@pytest.mark.parametrize("field", ["legal_name", "vat_id", "billing_contact"])
def test_q06_account_data_blocks(field):
    q, a = clean()
    a[field] = None
    assert _blocked_by(run(q, a)) == ["Q-06"]


def test_q08_academic_price_without_verification_blocks():
    q, a = clean()
    q["lines"][0].update(applicable_list="7200.00", net_amount="7200.00")
    assert _blocked_by(run(q, a)) == ["Q-08"]
    a["academic_verified"] = True
    r = run(q, a)
    assert r.valid and r.warnings == []


def test_q10_two_platform_skus_block():
    q, a = clean()
    q["lines"].append(_line(3, "PLT-ENT-CLD", 1, 1, "60000.00", "60000.00"))
    assert _blocked_by(run(q, a)) == ["Q-10"]


@pytest.mark.parametrize("rule,mutate", [
    ("Q-02", lambda q: q["lines"][0].update(list_price="11000.00")),
    ("Q-03", lambda q: q["lines"].append(_line(3, "PLT-PRO-USER", 1, 41, "900.00", "36900.00"))),
    ("Q-05", lambda q: q["lines"][1].update(quantity=9999, net_amount="9999.00")),
    ("Q-09", lambda q: q["lines"].append(_line(3, "CMP-OVG", 1, 1000, "1.20", "1200.00"))),
])
def test_warn_rules_route_as_normal(rule, mutate):
    q, a = clean()
    mutate(q)
    r = run(q, a)
    assert r.valid and rule in {w.rule for w in r.warnings}
    assert roles(r) == "none"


def test_q03_fifty_users_is_fine():
    q, a = clean()
    q["lines"].append(_line(3, "PLT-PRO-USER", 1, 40, "900.00", "36000.00"))
    assert run(q, a).warnings == []


def test_q04_premium_support_with_enterprise_warns():
    q, a = clean("ent")
    q["lines"].append(_line(3, "SUP-PREM", 1, 1, "3000.00", "3000.00"))
    r = run(q, a)
    assert r.valid and [w.rule for w in r.warnings] == ["Q-04"]


# ---- Q-11 line arithmetic (±0.01) and Q-12 provenance ------------------------------------------------

@pytest.mark.parametrize("net,warns", [("9999.99", False), ("10000.01", False), ("9999.98", True), ("10000.02", True)])
def test_q11_tolerance(net, warns):
    q, a = clean()
    q["lines"][1]["net_amount"] = net
    r = run(q, a)
    assert r.valid and roles(r) == "none"
    assert ("Q-11" in {w.rule for w in r.warnings}) is warns
    if warns:
        dc = [d for d in r.discount_checks if d.line == 2][0]
        assert dc.expected_net == "10000.00" and dc.stated_net == net


@pytest.mark.parametrize("approver,ref,warns", [
    ("Sales Manager", "CPQ-1", False),
    ("CPQ auto-approval", "CPQ-2", False),
    (None, "CPQ-3", True),
    ("Sales Manager", None, True),
    (None, None, True),
])
def test_q12_discount_provenance(approver, ref, warns):
    q, a = clean()
    q["lines"][0].update(discount_pct="15", net_amount="10200.00", discount_approved_by=approver, cpq_approval_ref=ref)
    r = run(q, a)
    assert r.valid and roles(r) == "none"
    assert ("Q-12" in {w.rule for w in r.warnings}) is warns
    dc = r.discount_checks[0]
    assert (dc.discount_approved_by, dc.cpq_approval_ref) == (approver, ref)


# ---- segment binding: only the referenced contract -----------------------------------------------

def _expansion(contracts, ref, start="2028-01-01", end="2028-12-31", notice=45, deal_type="expansion", term=12):
    q, a = clean()
    q.update(deal_type=deal_type, amended_contract_ref=ref, quote_date="2027-12-06",
             start_date=start, end_date=end, term_months=term)
    q["non_standard_terms"]["non_renewal_notice_days"] = notice
    q["lines"] = [_line(1, "CMP-CRED", 1, 10000, "1.00", "10000.00")]
    a["contracts"] = contracts
    return run(q, a)


PRO = {"contract_ref": "CT-PRO", "platform_sku": "PLT-PRO", "start_date": "2027-04-01",
       "end_date": "2028-12-31", "status": "Active"}
ENT = {"contract_ref": "CT-ENT", "platform_sku": "PLT-ENT-CLD", "start_date": "2027-01-01",
       "end_date": "2028-12-31", "status": "Active"}


def test_two_active_contracts_bind_to_the_referenced_one():
    to_ent = _expansion([PRO, ENT], "CT-ENT")
    to_pro = _expansion([PRO, ENT], "CT-PRO")
    assert to_ent.segment == "Enterprise" and "N-06" in rules_fired(to_ent)   # 45 < 60
    assert to_pro.segment == "SMB / Mid-Market" and "N-06" not in rules_fired(to_pro)  # 45 in 30-60


def test_early_renewal_binds_to_contract_being_renewed():
    old = dict(ENT, end_date="2028-01-31")
    draft = {"contract_ref": "CT-NEW", "platform_sku": "PLT-PRO", "start_date": "2027-10-01",
             "end_date": "2028-09-30", "status": "Draft"}
    r = _expansion([old, draft], "CT-ENT", start="2027-12-15", end="2028-12-14", notice=75, deal_type="renewal")
    assert r.valid and r.segment == "Enterprise" and roles(r) == "none"


@pytest.mark.parametrize("contracts,ref", [
    ([PRO, ENT], None),                                          # missing reference
    ([PRO, ENT], "CT-OTHER"),                                    # not a contract of this account
    ([dict(ENT, account_ref="ACC-9999")], "CT-ENT"),             # belongs to another account
    ([dict(ENT, status="Expired")], "CT-ENT"),                   # not active
    ([dict(ENT, start_date="2028-06-01")], "CT-ENT"),            # not active on the start date
])
def test_bad_reference_blocks_under_q10(contracts, ref):
    r = _expansion(contracts, ref)
    assert _blocked_by(r) == ["Q-10"] and roles(r) == "none (not routed)"


def test_q07_expansion_must_coterm():
    r = _expansion([ENT], "CT-ENT", end="2028-11-30", term=11)  # contract ends 2028-12-31
    assert _blocked_by(r) == ["Q-07"]


def test_q07_expansion_without_reference_cannot_coterm():
    """An expansion with its own platform line passes Q-10, but with no amended_contract_ref
    there is nothing to co-term against, so Q-07 blocks."""
    q, a = clean()
    q["deal_type"] = "expansion"
    assert _blocked_by(run(q, a)) == ["Q-07"]
