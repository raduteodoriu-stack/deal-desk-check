"""DD-004: the quote engine against the hand-written DD-003 answer keys.

Every DL-xx deal and QT-xx quote-only case must match answer_keys.csv /
quote_keys.csv: valid flag, blocking rule, warnings, approvers with rules,
segment, booked ARR, ACV, TCV, concession value and ARR schedule. Plus the
contract-value cases named in the card (free months, bonus credits, DD-002
worked examples), threshold swap, discount records and the batch CSV.
Offline: no network, no Salesforce.
"""
from __future__ import annotations

import copy
import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest

from dealdesk.models import Quote
from dealdesk.quote import contract_values
from dealdesk.review import (
    format_approvers,
    format_warnings,
    load_case,
    review_case,
    review_quote,
    run_batch,
)
from dealdesk.rules import RulesError, load_rules

ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "rules" / "deal_desk_rules_v1.4.json"
TESTS = ROOT / "tests"


@pytest.fixture(scope="module")
def rules():
    return load_rules(RULES_PATH, expected_version="1.4")


def _rows(name: str) -> list[dict]:
    with (TESTS / name).open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


DEAL_KEYS = _rows("answer_keys.csv")
QUOTE_KEYS = _rows("quote_keys.csv")


# ---- answer keys ---------------------------------------------------------------

@pytest.mark.parametrize("key", DEAL_KEYS, ids=lambda k: k["deal_id"])
def test_deal_matches_answer_key(rules, key):
    case = load_case(TESTS / "deals" / key["deal_id"])
    r = review_case(case, rules)
    assert key["rules_version"] == r.rules_version
    assert r.valid, [b.message for b in r.blocking]
    assert r.segment == key["segment"]
    assert format_approvers(r) == key["expected_approvers"]
    assert r.booked_arr == key["expected_booked_arr"]
    assert r.acv == key["expected_acv"]
    assert r.tcv == key["expected_tcv"]
    assert r.concession_value == key["expected_concession_value"]
    assert ";".join(r.arr_schedule) == key["expected_arr_schedule"]
    assert r.warnings == [], [w.message for w in r.warnings]


@pytest.mark.parametrize("key", DEAL_KEYS, ids=lambda k: k["deal_id"])
def test_deal_routing_matches_approvals_on_record(rules, key):
    """The approvals recorded on each deal's quote (status Approved) are exactly what the engine routes."""
    case = load_case(TESTS / "deals" / key["deal_id"])
    r = review_case(case, rules)
    recorded = {(a["role"], tuple(a["rules"])) for a in case.quote.get("approvals", []) if a["status"] == "Approved"}
    routed = {(a.role, tuple(a.rules)) for a in r.approvers}
    assert routed == recorded


@pytest.mark.parametrize("key", QUOTE_KEYS, ids=lambda k: k["quote_id"])
def test_quote_case_matches_key(rules, key):
    case = load_case(TESTS / "quotes" / f"{key['quote_id']}.json")
    r = review_case(case, rules)
    assert key["rules_version"] == r.rules_version
    assert r.valid == (key["expected_valid"] == "true"), [b.message for b in r.blocking]
    assert ";".join(sorted({b.rule for b in r.blocking})) == key["expected_blocking_rule"]
    assert format_warnings(r) == key["expected_warnings"]
    assert format_approvers(r) == key["expected_approvers"]
    assert (r.segment or "") == key["expected_segment"]
    assert (r.booked_arr or "") == key["expected_booked_arr"]
    assert (r.acv or "") == key["expected_acv"]
    assert (r.tcv or "") == key["expected_tcv"]
    assert (r.concession_value or "") == key["expected_concession_value"]


def test_invalid_quotes_carry_no_totals_and_are_not_routed(rules):
    for qid in ("QT-02", "QT-03", "QT-08", "QT-10", "QT-11", "QT-15"):
        r = review_case(load_case(TESTS / "quotes" / f"{qid}.json"), rules)
        assert not r.valid and r.approvers == []
        assert r.booked_arr is r.acv is r.tcv is r.concession_value is r.arr_schedule is None


# ---- contract values named in the card ---------------------------------------------

def test_dd002_worked_example_1_to_the_cent(rules):
    r = review_case(load_case(TESTS / "deals" / "DL-01"), rules)
    assert r.arr_schedule == ["146000.00", "193500.00", "231000.00"]
    assert r.step_ups == ["47500.00", "37500.00"]
    assert (r.acv, r.tcv) == ("190166.67", "578500.00")
    assert [a.role for a in r.approvers] == ["Deal Desk", "CFO", "CRO"]


def test_dd002_worked_example_2(rules):
    r = review_case(load_case(TESTS / "deals" / "DL-02"), rules)
    assert r.arr_schedule == ["42672.00", "42672.00"]
    assert r.tcv == "88944.00"
    assert r.approvers == []


def _line(no, sku, year, qty, lst, net, **kw):
    base = {"line_no": no, "sku": sku, "contract_year": year, "quantity": qty, "list_price": lst,
            "applicable_list": lst, "discount_pct": "0", "net_amount": net, "discount_approved_by": None,
            "cpq_approval_ref": None, "free_months": 0, "bonus": False}
    base.update(kw)
    return base


def test_free_months_three_years(rules):
    """3 years at 60,000 with 2 free months: ARR 60,000 x3, TCV 170,000, ACV 56,666.67, concession 10,000."""
    case = load_case(TESTS / "quotes" / "QT-05.json")
    q = copy.deepcopy(case.quote)
    q.update(term_months=36, end_date="2030-05-31")
    q["lines"] = [_line(i, "PLT-ENT-CLD", i, 1, "60000.00", "60000.00", free_months=2 if i == 1 else 0) for i in (1, 2, 3)]
    r = review_quote(q, case.account, rules)
    assert r.arr_schedule == ["60000.00", "60000.00", "60000.00"]
    assert (r.tcv, r.acv, r.concession_value) == ("170000.00", "56666.67", "10000.00")
    assert r.concessions[0].type == "free_months"


def test_bonus_credits_qt09_leave_arr_acv_tcv_unchanged(rules):
    case = load_case(TESTS / "quotes" / "QT-09.json")
    with_bonus = review_case(case, rules)
    q = copy.deepcopy(case.quote)
    q["lines"] = [ln for ln in q["lines"] if not ln["bonus"]]
    without = review_quote(q, case.account, rules)
    for f in ("arr_schedule", "booked_arr", "acv", "tcv"):
        assert getattr(with_bonus, f) == getattr(without, f)
    # 24,000 bonus credits a year at the 200k+ tier applicable list 0.90, two years
    assert with_bonus.concession_value == "43200.00"
    assert [c.value for c in with_bonus.concessions] == ["21600.00", "21600.00"]
    assert without.concession_value == "0.00"


def test_partial_year_qt06_annualised(rules):
    r = review_case(load_case(TESTS / "quotes" / "QT-06.json"), rules)
    assert r.arr_schedule == ["80000.00", "80000.00"]
    assert (r.acv, r.tcv) == ("80000.00", "120000.00")


def test_overage_is_excluded_and_warned(rules):
    case = load_case(TESTS / "quotes" / "QT-01.json")
    q = copy.deepcopy(case.quote)
    q["lines"].append(_line(3, "CMP-OVG", 1, 5000, "1.20", "6000.00"))
    r = review_quote(q, case.account, rules)
    assert r.valid and r.tcv == "22000.00" and r.booked_arr == "22000.00"
    assert "Q-09" in {w.rule for w in r.warnings}


def test_unknown_sku_warns_and_counts_at_stated_net(rules):
    case = load_case(TESTS / "quotes" / "QT-01.json")
    q = copy.deepcopy(case.quote)
    q["lines"].append(_line(3, "SVC-XYZ", 1, 1, "500.00", "500.00"))
    r = review_quote(q, case.account, rules)
    assert r.valid and "Q-02" in {w.rule for w in r.warnings}
    assert r.tcv == "22500.00" and r.booked_arr == "22000.00"


def test_unclassified_term_goes_to_legal(rules):
    case = load_case(TESTS / "quotes" / "QT-14.json")
    q = copy.deepcopy(case.quote)
    q["non_standard_terms"]["source_code_escrow"] = True
    r = review_quote(q, case.account, rules)
    legal = [a for a in r.approvers if a.role == "Legal"]
    assert legal and "unclassified term: source_code_escrow" in legal[0].reasons


def test_missing_required_field_is_invalid(rules):
    case = load_case(TESTS / "quotes" / "QT-01.json")
    q = copy.deepcopy(case.quote)
    del q["start_date"]
    r = review_quote(q, case.account, rules)
    assert not r.valid and "start_date" in r.blocking[0].message


# ---- rules source: no threshold in code ------------------------------------------------

def test_threshold_swap_in_rules_copy_changes_result(tmp_path):
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    for a in data["approval_rules"]:
        if a["id"] == "A-02":
            a["tcv_threshold"] = "50000.00"
    swapped = tmp_path / "deal_desk_rules_v1.4.json"
    swapped.write_text(json.dumps(data), encoding="utf-8")
    case = load_case(TESTS / "deals" / "DL-08")  # TCV 112,760: no approvers under the real file
    assert format_approvers(review_case(case, load_rules(RULES_PATH))) == "none"
    assert format_approvers(review_case(case, load_rules(swapped))) == "Deal Desk [A-04] | CRO [A-02]"


def test_rules_file_problems_stop(tmp_path):
    with pytest.raises(RulesError):
        load_rules(tmp_path / "missing.json")
    bad = tmp_path / "deal_desk_rules_v1.4.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(RulesError):
        load_rules(bad)
    with pytest.raises(RulesError):
        load_rules(RULES_PATH, expected_version="1.3")
    renamed = tmp_path / "deal_desk_rules_v1.5.json"
    renamed.write_text(RULES_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(RulesError):
        load_rules(renamed)


def test_case_written_for_another_rules_version_stops(rules):
    case = load_case(TESTS / "quotes" / "QT-01.json")
    case.rules_version = "1.3"
    with pytest.raises(RulesError):
        review_case(case, rules)


def test_money_is_decimal_never_float(rules):
    q = Quote.model_validate(load_case(TESTS / "quotes" / "QT-06.json").quote)
    v = contract_values(q, rules)
    assert all(isinstance(x, Decimal) for x in [*v.arr_schedule, v.acv, v.tcv, v.concession_value])


# ---- discount records and batch CSV ------------------------------------------------------

def test_discount_warnings_reach_result_batch_csv_and_records(rules, tmp_path):
    out = tmp_path / "out.csv"
    records = tmp_path / "records"
    rows = run_batch([TESTS / "deals", TESTS / "quotes"], rules, out, records, run_time="2027-01-01T00:00:00+00:00")
    assert len(rows) == 30
    by_case = {r["case_id"]: r for r in rows}
    assert by_case["QT-12"]["warnings"] == "Q-11:2;Q-12:3"
    assert by_case["QT-12"]["discount_warning_lines"] == "2;3"
    with out.open(encoding="utf-8") as fh:
        assert {r["case_id"] for r in csv.DictReader(fh)} == set(by_case)
    with (records / "discount_warnings.csv").open(encoding="utf-8") as fh:
        rec = list(csv.DictReader(fh))
    assert [(r["quote_number"], r["line"], r["warnings"]) for r in rec] == [
        ("Q-2027-0212", "2", "Q-11"), ("Q-2027-0212", "3", "Q-12")]
    assert rec[0]["expected_net"] == "20000.00" and rec[0]["stated_net"] == "19999.50"
    assert rec[1]["discount_approved_by"] == "" and rec[1]["cpq_approval_ref"] == ""
    assert all(r["rules_version"] == "1.4" for r in rec)
    # append-only: a second run adds rows, never rewrites
    run_batch([TESTS / "quotes"], rules, out, records)
    with (records / "discount_warnings.csv").open(encoding="utf-8") as fh:
        assert len(list(csv.DictReader(fh))) == 4


def test_batch_csv_matches_keys(rules, tmp_path):
    rows = {r["case_id"]: r for r in run_batch([TESTS / "deals", TESTS / "quotes"], rules,
                                                 tmp_path / "o.csv", tmp_path / "rec")}
    for k in DEAL_KEYS:
        row = rows[k["deal_id"]]
        assert (row["approvers"], row["booked_arr"], row["acv"], row["tcv"]) == (
            k["expected_approvers"], k["expected_booked_arr"], k["expected_acv"], k["expected_tcv"])
    for k in QUOTE_KEYS:
        row = rows[k["quote_id"]]
        assert (row["valid"], row["blocking_rules"], row["approvers"], row["tcv"]) == (
            k["expected_valid"], k["expected_blocking_rule"], k["expected_approvers"], k["expected_tcv"])


def test_records_not_writable_stops(rules, tmp_path):
    blocker = tmp_path / "records"
    blocker.write_text("a file where the folder should be", encoding="utf-8")
    with pytest.raises(OSError):
        run_batch([TESTS / "quotes"], rules, tmp_path / "o.csv", blocker)
