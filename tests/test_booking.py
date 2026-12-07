"""DD-010: booking queue, send back / book actions, booking log, Finance export and reconciliation.

Offline only (no org): the comparator's one-line summary, the Salesforce source for the queue (fields,
validation rules, Flows, actions, list view, report, permissions), rules v1.6, the test-data ARR schedule,
and the export + three-way reconciliation on a replayed `sf data query --json` output.
"""
from __future__ import annotations

import copy
import csv
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SF = ROOT / "salesforce" / "force-app" / "main" / "default"
sys.path.insert(0, str(ROOT / "tools" / "sf"))

import booking_export as bx  # noqa: E402
import build_test_data as btd  # noqa: E402
from dealdesk.compare.export_sf import SUMMARY_MAX, summary  # noqa: E402
from dealdesk.rules import load_rules  # noqa: E402

DEALS = ROOT / "tests" / "deals"
RULES_14 = load_rules(ROOT / "rules" / "deal_desk_rules_v1.4.json")
V15 = json.loads((ROOT / "rules" / "deal_desk_rules_v1.5.json").read_text(encoding="utf-8"))
V16 = json.loads((ROOT / "rules" / "deal_desk_rules_v1.6.json").read_text(encoding="utf-8"))
NEW_FLOWS = ["DD_Opportunity_Booking_Stamp", "DD_Booking_Status_Log", "DD_Book_Deal", "DD_Send_Back"]


def result(deal: str) -> dict:
    return json.loads((DEALS / deal / "contract_check_result.json").read_text(encoding="utf-8"))


def fields_of(obj: str) -> set[str]:
    return {p.name.replace(".field-meta.xml", "") for p in (SF / "objects" / obj / "fields").glob("*.field-meta.xml")}


def picklist(obj: str, fld: str) -> list[str]:
    text = (SF / "objects" / obj / "fields" / f"{fld}.field-meta.xml").read_text()
    return re.findall(r"<fullName>([^<]+)</fullName>\s*<default>", text)


# ---------------------------------------------------------------- DEC-60 B: the reason line
def test_summary_reads_like_a_finding():
    assert summary(result("DL-08")) == "C-11 payment terms days: expected 30, found 60"


def test_pass_has_no_summary():
    assert summary(result("DL-01")) == ""


def test_summary_puts_root_causes_first_and_counts_the_rest():
    s6 = summary(result("DL-06"))  # C-09 is the root, C-08 and C-10 follow from it
    assert s6.startswith("C-09 ") and s6.index("C-08") < s6.index("C-10") and "(+1 more)" in s6
    s14 = summary(result("DL-14"))  # missing page (C-20) explains the unreadable fields (C-19)
    assert s14.startswith("C-20 page 4") and "(+7 more)" in s14


def test_summary_fits_the_field_and_caps_the_rules():
    many = {"findings": [{"rule": f"C-{i:02d}", "item": "x" * 60, "expected": "a", "found": "b"} for i in range(1, 9)]}
    s = summary(many)
    assert len(s) <= SUMMARY_MAX and s.endswith("…")
    few = {"findings": [{"rule": f"C-{i:02d}", "item": "x", "expected": "a", "found": "b"} for i in range(1, 6)]}
    assert summary(few).endswith("+2 more rules")
    for d in sorted(p.name for p in DEALS.glob("DL-*")):
        assert len(summary(result(d))) <= SUMMARY_MAX


# ---------------------------------------------------------------- rules v1.6
def test_v16_only_adds_send_back_codes():
    a, b = copy.deepcopy(V15), copy.deepcopy(V16)
    for k in ("rules_version", "change_log"):
        a.pop(k), b.pop(k)
    codes = b["contract_checks"].pop("send_back_reason_codes")
    assert a == b
    assert codes[-1] == "other" and len(codes) == len(set(codes))
    assert V16["rules_version"] == "1.6" and V16["change_log"][-1]["version"] == "1.6"


def test_send_back_picklist_is_the_rules_list():
    assert picklist("Opportunity", "Send_Back_Reason_Code__c") == V16["contract_checks"]["send_back_reason_codes"]
    assert picklist("Contract_Check__c", "Clear_Reason_Code__c") == V16["contract_checks"]["override_reason_codes"]


# ---------------------------------------------------------------- DEC-59 A: the queue
QUEUE = ["Checking", "Review", "Blocked", "Sent Back", "Ready to Book"]


def test_booking_status_has_sent_back_and_queue_filters_use_real_values():
    values = picklist("Opportunity", "Booking_Status__c")
    assert values == ["Not Ready", "Checking", "Review", "Blocked", "Sent Back", "Ready to Book", "Booked"]
    for p in [SF / "objects/Opportunity/listViews/DD_Booking_Queue.listView-meta.xml",
              SF / "reports/DD_Booking/DD_Booking_Queue_by_Status.report-meta.xml"]:
        found = re.search(r"<value>(Checking[^<]*)</value>", p.read_text()).group(1).split(",")
        assert found == QUEUE, p.name
    for p in (SF / "objects/Opportunity").rglob("*.xml"):
        for v in re.findall(r'"(Not Ready|Checking|Review|Blocked|Sent Back|Ready to Book|Booked)"', p.read_text()):
            assert v in values


def test_next_owner_covers_every_open_status():
    text = (SF / "objects/Opportunity/fields/Next_Owner__c.field-meta.xml").read_text()
    for status in QUEUE:
        assert f"&quot;{status}&quot;" in text or f'"{status}"' in text


def test_list_view_and_report_columns_exist():
    opp = fields_of("Opportunity")
    lv = (SF / "objects/Opportunity/listViews/DD_Booking_Queue.listView-meta.xml").read_text()
    for col in re.findall(r"<columns>(\w+__c)</columns>", lv):
        assert col in opp, col
    rep = (SF / "reports/DD_Booking/DD_Booking_Queue_by_Status.report-meta.xml").read_text()
    for col in re.findall(r"Opportunity\.(\w+__c)", rep):
        assert col in opp, col


# ---------------------------------------------------------------- DEC-61 A: actions and the log
def flow(name: str) -> str:
    return (SF / "flows" / f"{name}.flow-meta.xml").read_text()


@pytest.mark.parametrize("name", NEW_FLOWS + ["DD_Contract_Check_Latest", "DD_Opportunity_Closed_Won"])
def test_flow_fields_exist(name):
    known = fields_of("Opportunity") | fields_of("Contract_Check__c") | fields_of("Booking_Event__c")
    for fld in set(re.findall(r"\b([A-Za-z0-9_]+__c)\b", flow(name))) - {"Booking_Event__c", "Contract_Check__c"}:
        assert fld in known, f"{name}: {fld}"


def test_screen_flows_are_actions_only_the_right_people_can_run():
    for name, label in [("DD_Book_Deal", "Book deal"), ("DD_Send_Back", "Send back to AE")]:
        qa = (SF / f"quickActions/Opportunity.{name}.quickAction-meta.xml").read_text()
        assert f"<flowDefinition>{name}</flowDefinition>" in qa and f"<label>{label}</label>" in qa
        assert "<isAdditionalPermissionRequiredToRun>true</isAdditionalPermissionRequiredToRun>" in flow(name)
        assert f"Opportunity.{name}" in (SF / "layouts/Opportunity-Opportunity Layout.layout-meta.xml").read_text()
    grants = {p.name.split(".")[0]: set(re.findall(r"<flow>(\w+)</flow>", p.read_text()))
              for p in (SF / "permissionsets").glob("*.xml")}
    assert {ps for ps, f in grants.items() if "DD_Book_Deal" in f} == {"DD_Finance"}
    assert {ps for ps, f in grants.items() if "DD_Send_Back" in f} == {"DD_Finance", "DD_Deal_Desk"}


def test_booking_log_is_read_only_for_everyone():
    for p in (SF / "permissionsets").glob("*.xml"):
        block = re.search(r"<objectPermissions>((?:(?!</objectPermissions>).)*<object>Booking_Event__c</object>.*?)</objectPermissions>",
                          p.read_text(), re.S).group(1)
        assert "<allowRead>true</allowRead>" in block
        for perm in ("allowCreate", "allowEdit", "allowDelete", "modifyAllRecords"):
            assert f"<{perm}>false</{perm}>" in block, (p.name, perm)


def test_book_only_from_ready_to_book_and_send_back_needs_a_reason():
    gate = (SF / "objects/Opportunity/validationRules/DD_Booked_Needs_Passed_Check.validationRule-meta.xml").read_text()
    assert 'PRIORVALUE(Booking_Status__c), "Ready to Book"' in gate and "$Permission.Book_Deal" in gate
    sb = (SF / "objects/Opportunity/validationRules/DD_Send_Back_Rules.validationRule-meta.xml").read_text()
    for needed in ("$Permission.Clear_Contract_Check", "$Permission.Book_Deal", "Send_Back_Reason_Code__c",
                   '"other"', "Send_Back_Note__c"):
        assert needed in sb


def test_log_writes_every_event_field_and_takes_reasons_from_the_right_place():
    text = flow("DD_Booking_Status_Log")
    written = set(re.findall(r"<field>(\w+)</field>", text.split("<recordCreates>")[1].split("</recordCreates>")[0]))
    assert written == fields_of("Booking_Event__c")
    assert "<filterFormula>ISCHANGED({!$Record.Booking_Status__c})</filterFormula>" in text
    assert "getLatestCheck.Clear_Reason_Code__c" in text and "$Record.Send_Back_Reason_Code__c" in text
    stamp = flow("DD_Opportunity_Booking_Stamp")
    assert "$Record.Booking_Date__c" in stamp and "$Record.Booked_By__c" in stamp and "RecordBeforeSave" in stamp


def test_latest_check_flow_copies_the_reason_and_closed_won_starts_the_clock():
    assert "<field>Latest_Check_Reason__c</field>" in flow("DD_Contract_Check_Latest")
    assert "$Record.Queue_Entered_At__c" in flow("DD_Opportunity_Closed_Won")


# ---------------------------------------------------------------- DEC-62 A: ARR schedule and export
def opp(deal: str) -> dict:
    return json.loads((DEALS / deal / "opportunity.json").read_text(encoding="utf-8"))


def test_test_data_carries_the_arr_schedule():
    quotes, deals = btd.load_cases()
    rows = {r["Deal_Id__c"]: r for r in btd.opportunity_rows(RULES_14, quotes, deals)}
    assert rows["DL-01"]["ARR_Y1__c"] == "146000.00" and rows["DL-01"]["ARR_Y3__c"] == "231000.00"
    assert rows["DL-01"]["ARR_Y4__c"] is None
    for c in deals:
        sched = [rows[c["key"]][f"ARR_Y{y}__c"] for y in range(1, 5)]
        assert [s for s in sched if s is not None] == opp(c["key"])["arr_schedule"]
        assert sched[0] == opp(c["key"])["booked_arr"]
    assert all(rows[c["key"]].get("ARR_Y1__c") is None for c in quotes)
    with pytest.raises(ValueError):
        btd.arr_schedule_columns(["1"] * 5)


def test_queue_backfill_uses_the_first_check(tmp_path):
    f = tmp_path / "checks.csv"
    f.write_text("Check_Key__c,Opportunity__r.Deal_Id__c,Run_At__c\nDL-01-R002,DL-01,2026-12-05T10:00:00Z\n"
                 "DL-01-R001,DL-01,2026-12-01T09:00:00Z\nDL-02-R001,DL-02,2026-12-02T09:00:00Z\n")
    _, deals = btd.load_cases()
    rows = btd.queue_backfill_rows(deals, f)
    assert rows == [{"Deal_Id__c": "DL-01", "Queue_Entered_At__c": "2026-12-01T09:00:00Z"},
                    {"Deal_Id__c": "DL-02", "Queue_Entered_At__c": "2026-12-02T09:00:00Z"}]
    assert btd.queue_backfill_rows(deals, tmp_path / "missing.csv") == []


def sf_rows(deals: list[str], booking_date: str = "2026-12-07", **override) -> dict:
    records = []
    for d in deals:
        o = opp(d)
        rec = {"Deal_Id__c": d, "Name": f"{d} test", "Account": {"Name": "Acme", "Account_Ref__c": o["account_ref"]},
               "CloseDate": o["close_date"], "Booking_Date__c": booking_date, "Booked_By__r": {"Name": "Fin User"},
               "Term_Months__c": o["term_months"], "Booked_ARR__c": float(o["booked_arr"]), "ACV__c": float(o["acv"]),
               "TCV__c": float(o["tcv"]), "Concession_Value__c": float(o["concession_value"])}
        for y in range(1, 5):
            rec[f"ARR_Y{y}__c"] = float(o["arr_schedule"][y - 1]) if y <= len(o["arr_schedule"]) else None
        rec.update(override.get(d, {}))
        records.append(rec)
    return {"status": 0, "result": {"records": records, "totalSize": len(records)}}


def sf_agg(deals: list[str], extra_arr: str = "0") -> dict:
    arr = sum(Decimal(opp(d)["booked_arr"]) for d in deals) + Decimal(extra_arr)
    tcv = sum(Decimal(opp(d)["tcv"]) for d in deals)
    return {"status": 0, "result": {"records": [{"n": len(deals), "arr": float(arr), "tcv": float(tcv)}]}}


def run(tmp_path, rows, agg, period="2026-12"):
    (tmp_path / "rows.json").write_text(json.dumps(rows))
    (tmp_path / "agg.json").write_text(json.dumps(agg))
    code = bx.main(["--period", period, "--rows-json", str(tmp_path / "rows.json"), "--agg-json", str(tmp_path / "agg.json"),
                    "--out-dir", str(tmp_path / "out"), "--report-dir", str(tmp_path / "rep")])
    return code, (tmp_path / "rep" / f"booking_recon_{period}.md").read_text(encoding="utf-8")


def test_three_booked_deals_reconcile(tmp_path):
    deals = ["DL-01", "DL-02", "DL-03"]
    code, report = run(tmp_path, sf_rows(deals), sf_agg(deals))
    assert code == 0 and "**Result: RECONCILED**" in report
    assert "| Σ Booked ARR | €223,852.00 | €223,852.00 | €223,852.00 | not run | ✓ |" in report
    with (tmp_path / "out" / "booking_export_2026-12.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == bx.EXPORT_COLUMNS
    assert rows[0]["arr_y1"] == "146000.00" and rows[0]["arr_y3"] == "231000.00" and rows[0]["arr_y4"] == ""


def test_salesforce_total_that_does_not_match_the_file_is_caught(tmp_path):
    deals = ["DL-01", "DL-02"]
    code, report = run(tmp_path, sf_rows(deals), sf_agg(deals, extra_arr="1000"))
    assert code == 1 and "NOT RECONCILED" in report and "Σ Booked ARR: Salesforce" in report


def test_schedule_or_arr_that_disagrees_with_the_engine_is_caught(tmp_path):
    deals = ["DL-01", "DL-08"]
    rows = sf_rows(deals, **{"DL-08": {"ARR_Y2__c": 60000.0}, "DL-01": {"Booked_ARR__c": 146500.0, "ARR_Y1__c": 146500.0}})
    agg = sf_agg(deals, extra_arr="500")
    code, report = run(tmp_path, rows, agg)
    assert code == 1
    assert "DL-08: ARR schedule ≠ engine" in report
    assert "DL-01: engine ARR_1 €146,000.00" in report
    assert "Σ Booked ARR: engine €202,380.00 vs export €202,880.00" in report


def test_arr_y1_must_equal_booked_arr(tmp_path):
    code, report = run(tmp_path, sf_rows(["DL-03"], **{"DL-03": {"ARR_Y1__c": 35000.0}}), sf_agg(["DL-03"]))
    assert code == 1 and "DL-03: ARR Y1 ≠ Booked ARR" in report


def test_empty_period_reconciles_to_zero(tmp_path):
    code, report = run(tmp_path, sf_rows([]), {"status": 0, "result": {"records": [{"n": 0, "arr": None, "tcv": None}]}}, "2027-01")
    assert code == 0 and "no deals booked in this period" in report


def test_queries_select_only_booked_deals_in_the_month():
    q = bx.rows_soql("2027-02")
    assert "Booking_Status__c = 'Booked'" in q and ">= 2027-02-01" in q and "<= 2027-02-28" in q
    assert "SUM(Booked_ARR__c) arr" in bx.agg_soql("2027-02")
    opp_fields = fields_of("Opportunity")
    for f in bx.FIELDS:
        if f.endswith("__c") and "." not in f:
            assert f in opp_fields, f
