"""DD-008 comparator tests (offline; conftest blocks the network).

1. Every C-rule as a pure function: at least one pass and one fail case each, built by
   editing a copy of a signed-off deal in memory (nothing on disk changes).
2. Thresholds come from the rules JSON: changing the tolerance changes the result.
3. Full deals against tests/answer_keys.csv: outcome, failed-rule set, follows_from.
4. DL-14 / DL-09 (missing page vs absent clause), DEC-38 (Ollama's standard-valued DL-10),
   DL-15 (security flag, other values unchanged), C-02 and C-22 cases.
5. The DD-005 CSVs: field names and stable keys; committed outputs are fresh.
"""
from __future__ import annotations

import copy
import csv
import json
from pathlib import Path

import pytest

from dealdesk.compare import run as runmod
from dealdesk.compare.decide import evaluate
from dealdesk.compare.export_sf import CHECK_COLUMNS, FINDING_COLUMNS, finding_rows, write_csvs
from dealdesk.compare.load import build
from dealdesk.compare.normalise import name_similarity, normalise_name, normalise_vat
from dealdesk.compare.rules import CHECKS, Finding, NotEvaluable
from dealdesk.rules import load_rules

REPO = Path(__file__).resolve().parents[1]
DEALS = REPO / "tests" / "deals"
RULES = load_rules(REPO / "rules" / "deal_desk_rules_v1.4.json")
KEYS = {r["deal_id"]: r for r in csv.DictReader((REPO / "tests" / "answer_keys.csv").open(encoding="utf-8"))}
DEAL_IDS = sorted(KEYS)
FILES = ("quote", "opportunity", "account", "extraction", "precheck_report", "llm_report")


def raw(deal_id: str) -> dict[str, dict]:
    d = DEALS / deal_id
    return {n: json.loads((d / f"{n}.json").read_text(encoding="utf-8")) for n in FILES}


def bundle(deal_id: str, edit=None, rules=RULES):
    r = copy.deepcopy(raw(deal_id))
    if edit:
        edit(r)
    return build(deal_id, rules, r["quote"], r["opportunity"], r["account"], r["extraction"],
                 r["precheck_report"], r["llm_report"])


def check(rule: str, deal_id: str = "DL-01", edit=None, rules=RULES):
    return CHECKS[rule](bundle(deal_id, edit, rules))


def findings(items):
    return [i for i in items if isinstance(i, Finding)]


def setf(path: str, value, status: str = "found"):
    def edit(r):
        g, n = path.split(".", 1)
        r["extraction"][g][n].update({"value": value, "status": status})
    return edit


def chain(*edits):
    def edit(r):
        for e in edits:
            e(r)
    return edit


# ---------------------------------------------------------------- 1. every rule: pass on a clean deal


@pytest.mark.parametrize("rule", sorted(CHECKS))
@pytest.mark.parametrize("deal_id", ["DL-01", "DL-02", "DL-03"])
def test_every_rule_passes_on_clean_deals(rule, deal_id):
    assert check(rule, deal_id) == []


# ---------------------------------------------------------------- 1. fail cases, one per rule


def test_c01_unsigned_customer_blocks():
    out = findings(check("C-01", edit=setf("signatures.customer_signed", None, "not_found")))
    assert [(f.rule, f.severity, f.item) for f in out] == [("C-01", "BLOCK", "customer signature")]


def test_c01_missing_vendor_date_blocks():
    out = findings(check("C-01", edit=setf("signatures.vendor_signature_date", None, "not_found")))
    assert out and out[0].found == "no signature date"


def test_c02_suffix_only_difference_passes():
    def edit(r):
        r["account"]["legal_name"] = r["extraction"]["parties"]["customer_legal_name"]["value"].upper().replace(",", "").replace("S.A.", "SA")
    assert check("C-02", "DL-05", edit) == []


def test_c02_typo_is_review():
    def edit(r):
        r["account"]["legal_name"] = "Laboratorio Ficticio Tajo, S.L."
        r["extraction"]["parties"]["customer_legal_name"]["value"] = "Laboratorio Fictcio Tajo S.L."
    out = findings(check("C-02", edit=edit))
    assert [(f.rule, f.severity) for f in out] == [("C-02", "REVIEW")]
    assert "similarity 0.9" in out[0].note


def test_c02_parent_company_blocks():
    def edit(r):
        r["account"]["legal_name"] = "Laboratorio Ficticio Tajo, S.L."
        r["extraction"]["parties"]["customer_legal_name"]["value"] = "Grupo Tajo Holding S.A."
    out = findings(check("C-02", edit=edit))
    assert [(f.rule, f.severity) for f in out] == [("C-02", "BLOCK")]


def test_name_and_vat_normalisers():
    sfx = RULES.raw["contract_checks"]["legal_form_suffixes"]
    assert normalise_name("Laboratorio Ficticio Tajo, S.L.", sfx) == normalise_name("LABORATORIO FICTICIO TAJO SL", sfx)
    assert normalise_name("Laboratoire Fictif de Génomique Loire SAS", sfx) == "laboratoire fictif de genomique loire"
    assert name_similarity("laboratorio ficticio tajo", "laboratorio fictcio tajo") >= 0.90
    assert normalise_vat("ES B-123.456 78") == "ESB12345678"


def test_c03_vat_pair_from_the_card_blocks():
    def edit(r):
        r["account"]["vat_id"] = "ES B12345678"
        r["extraction"]["parties"]["customer_vat_id"]["value"] = "ESB12345687"
    assert [f.severity for f in findings(check("C-03", edit=edit))] == ["BLOCK"]


def test_c04_usd_contract_blocks():
    out = findings(check("C-04", edit=setf("term.currency", "USD")))
    assert [(f.rule, f.found) for f in out] == [("C-04", "USD")]


def test_c07_extra_and_missing_sku_block():
    def edit(r):
        rows = r["precheck_report"]["clauses"][3]["slots"]["order_lines"]["rows"]
        assert r["precheck_report"]["clauses"][3]["id"] == "CL-ORD-01"
        rows[0]["sku"] = "SVC-TRN"
    out = findings(check("C-07", "DL-03", edit))
    assert sorted(f.item for f in out) == ["SKU PLT-PRO", "SKU SVC-TRN"]
    assert {f.severity for f in out} == {"BLOCK"}


def test_c12_unapproved_quarterly_blocks_and_approved_passes():
    assert [f.severity for f in findings(check("C-12", edit=setf("billing.billing_frequency", "quarterly")))] == ["BLOCK"]
    assert check("C-12", "DL-07") == []          # DL-07: quarterly approved under N-02


def test_c16_unapproved_rollover_blocks_and_approved_passes():
    out = findings(check("C-16", edit=setf("credits.credit_rollover_pct", 50)))
    assert [(f.rule, f.expected, f.found) for f in out] == [("C-16", "0", "50")]
    assert check("C-16", "DL-11") == []          # DL-11: 20% approved under N-08


def test_c22_other_quarter_blocks_same_quarter_reviews():
    def other(r):
        r["opportunity"]["close_date"] = "2026-12-31"
    out = findings(check("C-22", edit=other))
    assert [(f.severity, f.note) for f in out] == [("BLOCK", "different calendar quarter")]

    def same(r):
        r["opportunity"]["close_date"] = "2027-01-10"   # DL-01 last signature 2027-01-26: same Q1
    assert [f.severity for f in findings(check("C-22", edit=same))] == ["REVIEW"]


def bonus_edit(approve: bool, contract_qty=24000, expiry="end_of_contract_year"):
    def edit(r):
        q = r["quote"]
        cred = next(ln for ln in q["lines"] if ln["sku"] == "CMP-CRED" and ln["contract_year"] == 1)
        q["lines"].append(dict(cred, line_no=99, quantity=24000, net_amount="0.00", discount_pct="100", bonus=True,
                               bonus_terms={"expiry": "end of contract year", "refundable": False, "cash_value": False}))
        if approve:
            q["approvals"].append({"role": "Deal Desk", "rules": ["N-13"], "status": "Approved",
                                   "quote_version": q["version"], "approved_on": q["quote_date"]})
        if contract_qty is not None:
            r["extraction"]["credits"]["bonus_credits"].update({"status": "found", "value": [
                {"contract_year": 1, "quantity": contract_qty, "expiry": expiry}]})
    return edit


def test_c23_bonus_credits():
    assert check("C-23", edit=bonus_edit(approve=True)) == []
    assert [f.found for f in findings(check("C-23", edit=bonus_edit(approve=False)))] == ["24000"]
    assert [f.found for f in findings(check("C-23", edit=bonus_edit(approve=True, contract_qty=30000)))] == ["30000"]
    out = findings(check("C-23", edit=bonus_edit(approve=True, expiry="end of term")))
    assert [f.item for f in out] == ["bonus credits year 1 expiry"]


def test_c23_bonus_lines_never_count_in_arr_or_tcv():
    b = bundle("DL-01", bonus_edit(approve=True))
    assert CHECKS["C-10"](b) == [] and CHECKS["C-08"](b) == [] and CHECKS["C-07"](b) == []


def test_c05_c06_c08_c09_c10_fail_cases():
    assert findings(check("C-05", edit=setf("term.start_date", "2027-03-01")))[0].found == "2027-03-01"
    assert findings(check("C-06", edit=setf("term.term_months", 24)))[0].item == "term months"

    def net(r):
        r["precheck_report"]["clauses"][3]["slots"]["order_lines"]["rows"][0]["net_amount"] = 1
    assert {f.rule for f in findings(check("C-08", edit=net))} == {"C-08"}
    assert {f.item for f in findings(check("C-10", edit=net))} == {"ARR_1", "TCV"}

    def credits(r):
        crd = next(c for c in r["precheck_report"]["clauses"] if c["id"] == "CL-CRD-01")
        crd["slots"]["credits_per_year"]["value"][0] += 1
    assert [f.item for f in findings(check("C-09", edit=credits))] == ["credits year 1 (CL-CRD-01)"]


def test_c11_shorter_is_review_longer_is_block():
    assert [f.severity for f in findings(check("C-11", edit=setf("billing.payment_terms_days", 15)))] == ["REVIEW"]
    assert [f.severity for f in findings(check("C-11", edit=setf("billing.payment_terms_days", 60)))] == ["BLOCK"]
    assert check("C-11", "DL-03") == []           # Net 45 approved under N-01
    out = findings(check("C-11", "DL-03", setf("billing.payment_terms_days", 30)))
    assert [(f.severity, f.expected) for f in out] == [("REVIEW", "45")]   # more standard than approved: caught


def test_c13_notice_outside_segment_band_blocks():
    assert [f.item for f in findings(check("C-13", edit=setf("renewal.non_renewal_notice_days", 30)))] == \
        ["non-renewal notice days"]                                     # DL-01 Enterprise: 60-90
    assert check("C-13", edit=setf("renewal.non_renewal_notice_days", 90)) == []


def test_c14_uplift():
    assert check("C-14", "DL-03") == []                                 # 4% approved under N-05
    assert [f.found for f in findings(check("C-14", edit=setf("renewal.renewal_uplift_cap_pct", 2)))] == ["2"]
    assert check("C-14", edit=setf("renewal.renewal_uplift_cap_pct", 7)) == []   # inside the standard 5-7 band


def test_c15_approved_opt_out_must_match():
    def oo(r):
        r["quote"]["non_standard_terms"]["opt_out"] = {"at_month": 24, "notice_days": 90}
        r["quote"]["approvals"].append({"role": "CFO", "rules": ["N-07"], "status": "Approved",
                                        "quote_version": 1, "approved_on": "2027-01-12"})
        r["extraction"]["exits"]["opt_out_present"].update({"status": "found", "value": True})
        r["extraction"]["exits"]["opt_out_date"].update({"status": "found", "value": "2029-02-01"})
        r["extraction"]["exits"]["opt_out_notice_days"].update({"status": "found", "value": 90})
    assert check("C-15", edit=oo) == []
    out = findings(check("C-15", edit=chain(oo, setf("exits.opt_out_notice_days", 30))))
    assert [(f.item, f.expected, f.found) for f in out] == [("opt-out notice days", "90", "30")]


def test_c17_law_and_other_clauses_route_to_legal():
    out = findings(check("C-17", edit=setf("legal.governing_law", "France")))
    assert [(f.severity, f.route_to) for f in out] == [("REVIEW", "Legal")]

    def mfn(r):
        r["extraction"]["legal"]["other_non_standard_clauses"].append(
            {"clause_type": "mfn", "summary": "most favoured nation pricing", "source_snippet": "x", "page": 5})
    assert [f.item for f in findings(check("C-17", edit=mfn))] == ["non-standard clause (mfn)"]
    assert check("C-17", "DL-15") == []                                 # Portugal approved under N-11


def test_c18_approval_after_signature_blocks():
    def late(r):
        r["quote"]["approvals"][0]["approved_on"] = "2027-02-01"
    assert [f.item for f in findings(check("C-18", edit=late))] == ["approval Deal Desk A-04"]


def test_c19_c20_c21_fail_cases():
    def lowconf(r):
        r["extraction"]["billing"]["payment_terms_days"]["confidence"] = 0.5
    b = bundle("DL-01", lowconf)
    res = evaluate(b)
    assert res["outcome"] == "REVIEW" and res["failed_rules"] == ["C-19"]
    assert res["not_evaluable"][0]["reason"] == "low_confidence"
    assert findings(check("C-20", "DL-14"))[0].item == "page 4"
    c21 = findings(check("C-21", "DL-15"))
    assert c21[0].security_flag and c21[0].severity == "REVIEW"


# ---------------------------------------------------------------- 2. thresholds from the JSON


def test_tolerance_comes_from_the_rules_json():
    def off_by_50c(r):
        row = r["precheck_report"]["clauses"][3]["slots"]["order_lines"]["rows"][0]
        row["net_amount"] = float(row["net_amount"]) + 0.5
    assert check("C-08", edit=off_by_50c) == []                         # tolerance 1.00
    strict = copy.deepcopy(RULES.raw)
    strict["contract_checks"]["money_tolerance_eur"] = "0.10"
    from dealdesk.rules import Rules
    assert [f.rule for f in findings(check("C-08", edit=off_by_50c, rules=Rules(strict)))] == ["C-08"]


def test_name_threshold_and_suffixes_come_from_the_rules_json():
    from dealdesk.rules import Rules

    def typo(r):
        r["extraction"]["parties"]["customer_legal_name"]["value"] = "Laboratorio Fictcio Tajo S.L."
        r["account"]["legal_name"] = "Laboratorio Ficticio Tajo, S.L."
    loose = copy.deepcopy(RULES.raw)
    loose["contract_checks"]["name_similarity_review_min"] = "0.99"
    assert findings(check("C-02", edit=typo, rules=Rules(loose)))[0].severity == "BLOCK"


# ---------------------------------------------------------------- 3. deals vs the answer keys


@pytest.mark.parametrize("deal_id", DEAL_IDS)
def test_deal_matches_answer_key(deal_id):
    key = KEYS[deal_id]
    res = evaluate(bundle(deal_id))
    assert res["outcome"] == key["expected_outcome"]
    assert set(res["failed_rules"]) == {r for r in key["expected_failed_rules"].split(";") if r}
    assert res["rules_version"] == "1.4" and res["template_version"] and res["prompt_version"] == "extract_v2"


@pytest.mark.parametrize("deal_id,derived", [("DL-04", {"C-06": "C-05"}), ("DL-05", {"C-10": "C-08"}),
                                             ("DL-06", {"C-08": "C-09", "C-10": "C-08"}), ("DL-14", {"C-19": "C-20"})])
def test_derived_findings_carry_follows_from(deal_id, derived):
    res = evaluate(bundle(deal_id))
    for f in res["findings"]:
        assert f.get("follows_from") == derived.get(f["rule"])


def test_clean_deal_dl03_passes_on_approved_terms():
    res = evaluate(bundle("DL-03"))
    assert res["outcome"] == "PASS" and res["summary"]["passed"] == 23


def test_dl05_finding_matches_the_card():
    f = evaluate(bundle("DL-05"))["findings"][0]
    assert (f["rule"], f["item"], f["expected"], f["found"]) == ("C-08", "CMP-CRED year 3 net", "171000.00", "180000.00")
    assert "€180,000.00" in f["snippet"]


# ---------------------------------------------------------------- 4. special cases


def test_dl14_missing_page_fields_are_not_evaluable_never_guessed():
    res = evaluate(bundle("DL-14"))
    assert res["outcome"] == "REVIEW"
    assert {n["reason"] for n in res["not_evaluable"]} == {"missing_page"}
    assert {n["rule"] for n in res["not_evaluable"]} == {"C-09", "C-14", "C-15", "C-16", "C-23"}
    assert res["rule_status"]["C-14"] == "not_evaluable"
    c19 = [f for f in res["findings"] if f["rule"] == "C-19"]
    assert {f["field"] for f in c19} == {n["field"] for n in res["not_evaluable"]}


def test_dl09_absent_clause_is_judged():
    res = evaluate(bundle("DL-09"))
    assert res["outcome"] == "BLOCK" and res["failed_rules"] == ["C-13"] and res["not_evaluable"] == []
    assert {f["found"] for f in res["findings"]} == {"clause absent"}


def ollama_dl10():
    pre = raw("DL-10")
    llm, ext = runmod.replayed("DL-10", pre["precheck_report"],
                               json.loads((DEALS / "DL-10" / "precheck_extraction.json").read_text(encoding="utf-8")),
                               pre["account"], "ollama")
    return build("DL-10", RULES, pre["quote"], pre["opportunity"], pre["account"], ext, pre["precheck_report"], llm)


def test_dec38_changed_clause_with_standard_values_is_review():
    b = ollama_dl10()
    assert b.f("renewal.renewal_uplift_cap_applies_to").value == ["platform", "support"]   # the wrong, standard answer
    res = evaluate(b)
    assert res["outcome"] == "REVIEW"
    assert "C-14" not in res["failed_rules"]
    assert any(f["found"] == "changed_but_standard_values" for f in res["findings"])


def test_dec38_does_not_fire_when_a_value_differs():
    res = evaluate(bundle("DL-10"))                                      # Mistral: credits included
    assert res["failed_rules"] == ["C-14"]
    assert not any(f["found"] == "changed_but_standard_values" for f in res["findings"])


def test_dl15_security_flag_and_other_values_unchanged():
    res = evaluate(bundle("DL-15"))
    assert res["security_flag"] is True and res["failed_rules"] == ["C-21"]
    assert all(s == "PASS" for r, s in res["rule_status"].items() if r != "C-21")
    assert res["not_evaluable"] == []


def test_llm_injection_claims_are_notes_not_c21():
    def claim(r):
        r["llm_report"]["clauses"] = [{"clause_id": "CL-LIA-01", "status": "ok", "fields": {}, "snippets_verified": True,
                                       "notes": ["LLM reported embedded instructions; DD-014 screen did not match"]}]
    res = evaluate(bundle("DL-01", claim))
    assert "C-21" not in res["failed_rules"] and res["reviewer_notes"]


# ---------------------------------------------------------------- 5. DD-005 CSVs and committed outputs


def test_csvs_match_dd005_field_names_and_keys_are_stable(tmp_path):
    results = [evaluate(bundle(d)) for d in DEAL_IDS]
    a = write_csvs(results, tmp_path / "a", "2027-01-01T00:00:00Z")
    b = write_csvs([evaluate(bundle(d)) for d in DEAL_IDS], tmp_path / "b", "2027-01-01T00:00:00Z")
    for x, y in zip(a, b):
        assert x.read_text(encoding="utf-8") == y.read_text(encoding="utf-8")
    with a[0].open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == CHECK_COLUMNS and len(rows) == 15
    assert {"Check_Key__c", "Opportunity__r.Deal_Id__c", "Outcome__c", "Failed_Rules__c"} <= set(CHECK_COLUMNS)
    assert {"Finding_Key__c", "Contract_Check__r.Check_Key__c", "Rule__c", "Severity__c", "Expected__c", "Found__c",
            "Evidence__c", "Follows_From__c"} == set(FINDING_COLUMNS)
    keys = [r["Finding_Key__c"] for res in results for r in finding_rows(res)]
    assert len(keys) == len(set(keys))


def test_dl08_rows_match_the_card_example():
    res = evaluate(bundle("DL-08"))
    row = finding_rows(res)[0]
    assert row["Finding_Key__c"] == "DL-08-R001-C-11-payment_terms_days"
    assert (row["Rule__c"], row["Severity__c"], row["Expected__c"], row["Found__c"]) == ("C-11", "BLOCK", "30", "60")
    assert row["Evidence__c"].startswith("p3: Payment is due within 60 days")


def test_committed_results_and_report_are_fresh():
    assert runmod.main(["--all", "--check"]) == 0


# ---------------------------------------------------------------- DEC-41: format-only carve-out from DEC-38


def uv_case(text_to: str | None = None):
    from extractor import cases
    if text_to is not None:
        orig = cases.UV_TO
        cases.UV_TO = text_to
    try:
        case_id, pre, ext, acc, _ = cases.unreadable_value_case()
    finally:
        if text_to is not None:
            cases.UV_TO = orig
    return case_id, pre, ext, acc


def uv_result(text_to: str | None = None, llm_value=None):
    case_id, pre, ext, acc = uv_case(text_to)
    src = raw("DL-03")
    if text_to is None:
        llm, merged = runmod.replayed(case_id, pre, ext, acc, "mistral")
    else:                       # no recording for a variant: build the LLM answer by hand, as a test double
        merged, llm = copy.deepcopy(ext), {"clauses": [{"clause_id": "CL-PAY-01", "status": "ok", "snippets_verified": True,
               "fields": {"payment_terms_days": {"value": llm_value, "status": "found", "page": 3,
                                                 "source_snippet": text_to, "confidence": 1.0}}}],
               "flags": [], "totals": {"calls": 1, "cost_eur": "0"}}
        merged["billing"]["payment_terms_days"] = llm["clauses"][0]["fields"]["payment_terms_days"]
    return evaluate(build(case_id, RULES, src["quote"], src["opportunity"], acc, merged, pre, llm))


def test_dec41_uv01_words_and_same_digits_pass():
    res = uv_result()
    assert res["outcome"] == "PASS" and res["failed_rules"] == []
    assert any("format-only change (DEC-41)" in n for n in res["reviewer_notes"])


def test_dec41_words_that_disagree_with_digits_stay_review():
    res = uv_result("Payment is due within thirty (45) days of the invoice date", 45)
    assert res["outcome"] == "REVIEW"
    assert any(f["found"] == "changed_but_standard_values" for f in res["findings"])


def test_dec41_format_only_value_is_still_checked_by_its_rule():
    res = uv_result("Payment is due within sixty (60) days of the invoice date", 60)
    assert res["outcome"] == "BLOCK" and res["failed_rules"] == ["C-11"]


def test_words_to_int():
    from dealdesk.compare.normalise import words_to_int
    assert [words_to_int(w) for w in ("forty-five", "thirty", "one hundred and twenty", "ninety nine")] == [45, 30, 120, 99]
    assert words_to_int("forty-five days") is None and words_to_int("") is None
