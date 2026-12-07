"""DD-005: offline tests for the Salesforce tooling (no org, no network).

- the Custom Metadata in salesforce/ is generated from the current rules JSON and carries every threshold
- every field the CSVs, formulas and validation rules name exists in the source metadata
- the test-data CSVs reproduce the DD-003 net amounts in Salesforce terms (UnitPrice x Qty x (1 - Discount))
- the parity script matches a perfect org and reports a wrong one
"""
from __future__ import annotations

import csv
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SF = ROOT / "salesforce" / "force-app" / "main" / "default"
sys.path.insert(0, str(ROOT / "tools" / "sf"))

import build_test_data as btd  # noqa: E402
import flow_to_mermaid as f2m  # noqa: E402
import parity_check as pc  # noqa: E402
import rules_to_cmdt as r2c  # noqa: E402
from dealdesk.compare.export_sf import CHECK_COLUMNS, FINDING_COLUMNS  # noqa: E402
from dealdesk.review import load_case, review_case  # noqa: E402
from dealdesk.rules import load_rules  # noqa: E402

RULES = load_rules(ROOT / "rules" / "deal_desk_rules_v1.4.json")


def fields_of(obj: str) -> set[str]:
    return {p.name.replace(".field-meta.xml", "") for p in (SF / "objects" / obj / "fields").glob("*.field-meta.xml")}


STANDARD = {
    "Account": {"Name", "BillingCountryCode"},
    "Contract": {"StartDate", "ContractTerm", "Status"},
    "Product2": {"ProductCode", "Name", "IsActive", "Description"},
    "Pricebook2": {"Name", "IsActive", "Description"},
    "PricebookEntry": {"Pricebook2Id", "UnitPrice", "IsActive", "UseStandardPrice"},
    "Opportunity": {"Name", "StageName", "CloseDate"},
    "Quote": {"Name", "Status", "ExpirationDate"},
    "QuoteLineItem": {"PricebookEntryId", "Quantity", "UnitPrice", "Discount"},
}
RELATIONSHIPS = {  # relationship name -> (object it points to)
    "Account": "Account", "Opportunity": "Opportunity", "Pricebook2": "Pricebook2", "Product2": "Product2",
    "Quote": "Quote", "Amended_Contract__r": "Contract", "Opportunity__r": "Opportunity",
    "Contract_Check__r": "Contract_Check__c",
}


def assert_columns_exist(obj: str, columns: list[str]) -> None:
    own = fields_of(obj) | STANDARD.get(obj, set())
    for col in columns:
        if "." in col:
            rel, target_field = col.split(".", 1)
            assert rel in RELATIONSHIPS, f"{obj}: unknown relationship {rel}"
            target = RELATIONSHIPS[rel]
            assert target_field in fields_of(target), f"{obj}.{col}: {target}.{target_field} not in source"
            text = (SF / "objects" / target / "fields" / f"{target_field}.field-meta.xml").read_text()
            assert "<externalId>true</externalId>" in text, f"{target}.{target_field} must be an External ID"
        else:
            assert col in own, f"{obj}.{col} is not in the source metadata"


# ---------------------------------------------------------------- Custom Metadata
def test_cmdt_files_are_current():
    assert r2c.main(["--check"]) == 0


def test_cmdt_carries_every_threshold():
    recs = {r.name: r for r in r2c.build_records(RULES)}
    assert recs["A_02"].lower == Decimal("250000.00") and recs["A_02"].approvers == ["CRO"]
    assert recs["A_03"].lower == Decimal("500000.00") and recs["A_03"].approvers == ["CFO"]
    assert recs["N_03_MAX"].number == 36 and recs["N_12"].number == 90
    assert recs["N_08"].upper == 25 and recs["N_08_ABOVE"].allowed is False
    assert recs["N_13_B3"].allowed is False and recs["N_13_B2"].approvers == ["Deal Desk", "Finance"]
    assert (recs["N_06_PLT_PRO"].lower, recs["N_06_PLT_PRO"].upper) == (30, 60)
    assert (recs["N_06_PLT_ENT_CLD"].lower, recs["N_06_PLT_ENT_CLD"].upper) == (60, 90)
    assert recs["P_12"].number == Decimal("0.60")
    for r in recs.values():
        assert len(r.label) <= 40
        assert r.rule_id in ({a["id"] for a in RULES.raw["approval_rules"]} | set(RULES.n_rules) | {"P-06", "P-12"})


def test_cmdt_records_use_only_declared_fields():
    declared = fields_of("Deal_Desk_Rule__mdt")
    for f in (SF / "customMetadata").glob("Deal_Desk_Rule.*.md-meta.xml"):
        for name in re.findall(r"<field>([^<]+)</field>", f.read_text()):
            assert name in declared, f"{f.name}: {name}"


def test_formulas_name_existing_cmdt_records():
    names = {p.name.split(".")[1] for p in (SF / "customMetadata").glob("Deal_Desk_Rule.*.md-meta.xml")}
    for p in (SF / "objects").rglob("*.xml"):
        for rec, fld in re.findall(r"\$CustomMetadata\.Deal_Desk_Rule__mdt\.(\w+)\.(\w+)", p.read_text()):
            assert rec in names, f"{p.name}: record {rec}"
            assert fld in fields_of("Deal_Desk_Rule__mdt"), f"{p.name}: field {fld}"


# ---------------------------------------------------------------- field names used elsewhere
def test_dd008_import_columns_exist():
    assert_columns_exist("Contract_Check__c", CHECK_COLUMNS)
    assert_columns_exist("Contract_Check_Finding__c", FINDING_COLUMNS)


def test_test_data_columns_exist():
    assert_columns_exist("Opportunity", btd.OPP_COLUMNS)
    assert_columns_exist("Quote", btd.QUOTE_COLUMNS)
    assert_columns_exist("QuoteLineItem", btd.LINE_COLUMNS)


def test_quote_formula_and_rules_name_existing_fields():
    quote_fields = fields_of("Quote") | {"Status", "Pricebook2", "Account"}
    for p in list((SF / "objects" / "Quote" / "validationRules").glob("*.xml")) + [SF / "objects/Quote/fields/Blocking_Rule__c.field-meta.xml"]:
        text = re.sub(r"\$CustomMetadata\.\S+", "", p.read_text())
        for name in re.findall(r"\b([A-Za-z0-9_]+__c)\b", text):
            if name in ("Is_Academic__c", "Academic_Verified__c"):
                continue  # cross-object: Pricebook2 / Account
            assert name in quote_fields, f"{p.name}: {name}"


def test_every_blocking_rule_has_a_validation_rule():
    names = {p.name.split(".")[0] for p in (SF / "objects" / "Quote" / "validationRules").glob("*.xml")}
    for rid in ("Q-01", "Q-08", "Q-10", "N-07", "N-08", "N-10", "N-13"):
        assert "DD_Block_" + rid.replace("-", "") in names


# ---------------------------------------------------------------- test data
def test_lines_reproduce_dd003_net(tmp_path):
    quotes, _ = btd.load_cases()
    fake = {(pb, p["sku"]): f"01u{pb}{p['sku']}" for pb in (btd.PB_STD, btd.PB_ACAD) for p in RULES.raw["price_book"]}
    rows = btd.line_rows(RULES, quotes, fake)
    nets = {f"{c['key']}-{ln['line_no']}": Decimal(ln["net_amount"]) for c in quotes for ln in c["quote"]["lines"]}
    assert len(rows) == len(nets)
    q11 = set()  # lines DD-003 wrote with an inconsistent net on purpose (Q-11 warning, CPQ-owned)
    for c in quotes:
        res = review_case(load_case(ROOT / "tests" / "quotes" / f"{c['key']}.json"), RULES)
        q11 |= {f"{c['key']}-{dc.line}" for dc in res.discount_checks if "Q-11" in dc.warnings}
    off = set()
    for r in rows:
        total = Decimal(r["Quantity"]) * Decimal(r["UnitPrice"]) * (1 - Decimal(r["Discount"]) / 100)
        if abs(total - nets[r["Line_Key__c"]]) > Decimal("0.01"):
            off.add(r["Line_Key__c"])
    assert off == q11 == {"QT-12-2"}


def test_academic_quote_goes_on_academic_price_book():
    quotes, _ = btd.load_cases()
    acad = {c["key"] for c in quotes if btd.is_academic_quote(RULES, c["quote"])}
    assert "QT-10" in acad  # Q-08 case: academic price, account not verified
    assert "QT-04" not in acad


def test_build_writes_keyed_files(tmp_path):
    assert btd.main(["--out", str(tmp_path), "--std-pricebook-id", "01sX"]) == 0
    with (tmp_path / "09_quotes.csv").open() as fh:
        keys = [r["Quote_Key__c"] for r in csv.DictReader(fh)]
    assert keys == [f"QT-{i:02d}" for i in range(1, 16)]
    with (tmp_path / "08_opportunities.csv").open() as fh:
        opp = [r["Deal_Id__c"] for r in csv.DictReader(fh)]
    assert len(opp) == len(set(opp)) == 30
    assert not (tmp_path / "10_quote_lines.csv").exists()  # lines need the PBE IDs first


def test_ae_owns_opportunities_and_quotes_when_given(tmp_path, monkeypatch):
    monkeypatch.delenv("SF_AE_USERNAME", raising=False)
    btd.main(["--out", str(tmp_path / "none")])
    for name, col in (("08_opportunities.csv", btd.OPP_OWNER_COLUMN), ("09_quotes.csv", btd.QUOTE_OWNER_COLUMN)):
        with (tmp_path / "none" / name).open() as fh:
            assert col not in next(csv.reader(fh))
    monkeypatch.setenv("SF_AE_USERNAME", "ae@example.invalid")
    btd.main(["--out", str(tmp_path / "ae")])
    for name, col, n in (("08_opportunities.csv", btd.OPP_OWNER_COLUMN, 30), ("09_quotes.csv", btd.QUOTE_OWNER_COLUMN, 15)):
        with (tmp_path / "ae" / name).open() as fh:
            owners = [r[col] for r in csv.DictReader(fh)]
        assert owners == ["ae@example.invalid"] * n


def test_no_contact_personal_data_in_load_files(tmp_path, monkeypatch):
    monkeypatch.delenv("SF_AE_USERNAME", raising=False)
    btd.main(["--out", str(tmp_path)])
    text = "".join(p.read_text() for p in tmp_path.glob("*.csv"))
    assert "@" not in text  # billing contact emails are not loaded


# ---------------------------------------------------------------- parity
def _perfect_org() -> dict[str, dict]:
    out = {}
    for path in sorted((ROOT / "tests" / "quotes").glob("QT-*.json")):
        case = load_case(path)
        r = review_case(case, RULES)
        out[case.case_id] = {
            "Quote_Key__c": case.case_id,
            "Required_Approvers__c": ";".join(a.role for a in r.approvers),
            "Blocking_Rule__c": "" if r.valid else sorted(b.rule for b in r.blocking)[0],
            "Segment__c": r.segment or "",
        }
    return out


def test_parity_matches_a_perfect_org():
    rows = pc.compare(_perfect_org())
    assert len(rows) == 15 and all(not r.problems for r in rows)
    roles = {r.key: r.dd004_roles for r in rows}
    assert roles["QT-09"] == {"Deal Desk", "Finance", "CFO", "CRO"}


def test_parity_reports_differences():
    org = _perfect_org()
    org["QT-09"]["Required_Approvers__c"] = "Deal Desk;CFO;CRO"     # Finance missing (N-13 not seen)
    org["QT-02"]["Blocking_Rule__c"] = ""                            # N-08 not blocked
    org["QT-02"]["Required_Approvers__c"] = "Finance"
    del org["QT-15"]
    rows = {r.key: r for r in pc.compare(org)}
    assert rows["QT-09"].problems == ["missing in Salesforce: Finance"]
    assert any("blocking rule 'none'" in p for p in rows["QT-02"].problems)
    assert rows["QT-15"].problems == ["quote not found in the Salesforce query"]
    assert not rows["QT-01"].problems


def test_parity_report_section_is_replaced(tmp_path):
    rep = tmp_path / "report.md"
    rep.write_text("# Report\n\nintro\n", encoding="utf-8")
    rows = pc.compare(_perfect_org())
    pc.write_report(pc.table(rows, "1.4"), rep)
    pc.write_report(pc.table(rows, "1.4"), rep)
    text = rep.read_text()
    assert text.count(pc.BEGIN) == 1 and "15 of 15 quotes match" in text and text.startswith("# Report")


def test_parity_report_has_its_own_file():
    import dealdesk.compare.run as dd008_run

    assert pc.REPORT.name == "sf_parity_report.md"
    assert pc.REPORT != dd008_run.REPORT


def test_dd008_csv_values_fit_the_org_fields(tmp_path):
    """Severity picklist values and 255-character text fields, on a real DD-008 run."""
    from dealdesk.compare.run import main as compare_main
    compare_main(["--all", "--out", str(tmp_path), "--run-at", "2026-12-01T09:00:00Z"])
    with (tmp_path / "contract_checks.csv").open() as fh:
        checks = list(csv.DictReader(fh))
    with (tmp_path / "contract_check_findings.csv").open() as fh:
        finds = list(csv.DictReader(fh))
    assert len(checks) == 15 and {c["Outcome__c"] for c in checks} <= {"PASS", "REVIEW", "BLOCK"}
    assert {f["Severity__c"] for f in finds} <= {"BLOCK", "REVIEW"}
    keys = {c["Check_Key__c"] for c in checks}
    assert all(f["Contract_Check__r.Check_Key__c"] in keys for f in finds)
    assert len({f["Finding_Key__c"] for f in finds}) == len(finds)
    for f in finds:
        for col in ("Expected__c", "Found__c", "Evidence__c"):
            assert len(f[col]) <= 255
        assert len(f["Finding_Key__c"]) <= 120


# ---------------------------------------------------------------- rules v1.5 holiday calendar (DEC-48 A)
RULES_15 = load_rules(ROOT / "rules" / "deal_desk_rules_v1.5.json")


def test_v15_only_adds_the_holiday_calendar():
    a, b = dict(RULES.raw), dict(RULES_15.raw)
    for k in ("rules_version", "change_log", "business_hours"):
        a.pop(k), b.pop(k)
    assert a == b
    bh_a = {k: v for k, v in RULES.raw["business_hours"].items() if k != "holidays"}
    bh_b = {k: v for k, v in RULES_15.raw["business_hours"].items() if k not in ("holidays", "holiday_dates")}
    assert bh_a == bh_b
    assert RULES_15.raw["change_log"][-1]["version"] == "1.5"


def test_holiday_dates_are_the_ten_national_days_per_year():
    from datetime import date
    days = [date.fromisoformat(h["date"]) for h in RULES_15.raw["business_hours"]["holiday_dates"]]
    assert len(days) == len(set(days)) == 30
    for y in (2026, 2027, 2028):
        md = {(d.month, d.day) for d in days if d.year == y}
        assert {(1, 1), (1, 6), (5, 1), (8, 15), (10, 12), (11, 1), (12, 6), (12, 8), (12, 25)} <= md
    good_fridays = {d for d in days if (d.month, d.day) not in {(1, 1), (1, 6), (5, 1), (8, 15), (10, 12), (11, 1), (12, 6), (12, 8), (12, 25)}}
    assert good_fridays == {date(2026, 4, 3), date(2027, 3, 26), date(2028, 4, 14)}
    assert all(d.weekday() == 4 for d in good_fridays)


def test_only_weekday_holidays_become_records():
    from datetime import date
    hol = [r for r in r2c.build_records(RULES_15) if r.name.startswith("HOL_")]
    assert hol and all(date.fromisoformat(r.date).weekday() < 5 for r in hol)
    assert len(hol) == sum(1 for h in RULES_15.raw["business_hours"]["holiday_dates"]
                           if date.fromisoformat(h["date"]).weekday() < 5)
    assert {r.date for r in hol} >= {"2027-12-06", "2027-12-08"}  # the DEC-48 example week


def test_quote_approval_can_be_owned_by_a_queue():
    """Queues need an owner field: Quote_Approval__c must not be a master-detail child (DEC-47 B)."""
    obj = (SF / "objects/Quote_Approval__c/Quote_Approval__c.object-meta.xml").read_text()
    assert "ControlledByParent" not in obj
    assert "<type>MasterDetail</type>" not in (SF / "objects/Quote_Approval__c/fields/Quote__c.field-meta.xml").read_text()
    queues = list((SF / "queues").glob("*.queue-meta.xml"))
    assert len(queues) == 5 and all("Quote_Approval__c" in q.read_text() for q in queues)


def test_holiday_calendar_covers_next_year():
    """Guard (owner's request): fails once the calendar the org uses no longer covers next calendar year.
    Fix every Q4: add next year's dates in a new rules version, regenerate, deploy (salesforce/README.md, section 6)."""
    from datetime import date
    rules = load_rules(r2c.DEFAULT_RULES)
    years = {date.fromisoformat(h["date"]).year for h in rules.raw["business_hours"].get("holiday_dates", [])}
    nxt = date.today().year + 1
    assert nxt in years, (
        f"{r2c.DEFAULT_RULES.name} has holiday dates for {sorted(years)} but not {nxt}: add {nxt} in a new rules "
        f"version, run tools/sf/rules_to_cmdt.py and deploy (salesforce/README.md section 6)")


# ---- Flow 1 source (DEC-49 B) ----------------------------------------------------------------
FLOW1 = SF / "flows" / "DD_Route_Quote.flow-meta.xml"
FLOW_NS = {"m": "http://soap.sforce.com/2006/04/metadata"}
FLOW_STANDARD = {
    "Quote": {"Id", "AccountId"},
    "QuoteLineItem": {"Id", "QuoteId", "Quantity", "ListPrice"},
    "Contract": {"Id", "Status", "AccountId", "StartDate", "EndDate"},
    "Deal_Desk_Rule__mdt": {"DeveloperName"},
}


def _flow1():
    import xml.etree.ElementTree as ET
    root = ET.parse(FLOW1).getroot()

    def text(e, tag):
        x = e.find("m:" + tag, FLOW_NS)
        return None if x is None else x.text

    return root, text


def test_route_flow_references_resolve():
    """Every resource, element and record field the Flow names exists, and every element is reachable."""
    root, text = _flow1()
    kinds = ("assignments", "decisions", "loops", "recordLookups", "recordUpdates", "formulas", "variables", "textTemplates")
    names = {text(e, "name"): k for k in kinds for e in root.findall("m:" + k, FLOW_NS)}
    objects = {text(e, "name"): text(e, "object") for e in root.findall("m:recordLookups", FLOW_NS)}
    objects["varLine"] = "QuoteLineItem"
    ref_tags = {"elementReference", "targetReference", "leftValueReference", "assignToReference", "inputReference",
                "collectionReference", "assignNextValueToReference"}
    refs = set()
    for e in root.iter():
        tag = e.tag.split("}")[1]
        if tag in ref_tags and e.text:
            refs.add(e.text)
        elif tag in ("expression", "text") and e.text:
            refs |= set(re.findall(r"\{!([^}$][^}]*)\}", e.text))
    for ref in refs:
        head, _, fld = ref.partition(".")
        assert head in names, f"Flow 1 names an undefined resource: {ref}"
        if fld:
            obj = objects[head]
            assert fld in fields_of(obj) | FLOW_STANDARD[obj], f"Flow 1: {obj}.{fld} not in source"
    for e in root.findall("m:recordUpdates", FLOW_NS):
        for a in e.findall("m:inputAssignments", FLOW_NS):
            assert text(a, "field") in fields_of("Quote")
    targets = {e.text for e in root.iter() if e.tag.endswith("targetReference")}
    for name, kind in names.items():
        if kind in kinds[:5]:
            assert name in targets, f"Flow 1 element {name} is never reached"
    assert all(len(text(e, "expression")) <= 3900 for e in root.findall("m:formulas", FLOW_NS))


def test_route_flow_reads_existing_rule_records_and_types_no_threshold():
    """Thresholds come from Deal_Desk_Rule__mdt records that the generator writes; no rule number is typed in."""
    root, text = _flow1()
    names = {r.name for r in r2c.build_records(load_rules(r2c.DEFAULT_RULES))}
    for e in root.findall("m:recordLookups", FLOW_NS):
        if text(e, "object") != "Deal_Desk_Rule__mdt":
            continue
        for f in e.findall("m:filters", FLOW_NS):
            v = f.find("m:value/m:stringValue", FLOW_NS)
            if text(f, "field") == "DeveloperName" and v is not None:
                assert v.text in names, f"Flow 1 reads Deal_Desk_Rule.{v.text}, which the rules don't generate"
    exprs = " ".join(text(e, "expression") for e in root.findall("m:formulas", FLOW_NS))
    for n in ("250000", "500000", "36", "90", "0.6", "25"):
        assert not re.search(rf"(?<![\w.]){re.escape(n)}(?![\w.])", exprs), f"Flow 1 types the number {n}"


def test_route_flow_names_are_unique():
    """Salesforce needs every API name in a Flow to be unique, decision outcomes included."""
    root, text = _flow1()
    names = [e.text for e in root.iter() if e.tag.endswith("}name") and e.text]
    names = [n for n in names if not n.startswith(("BuilderType", "CanvasMode", "OriginBuilderType"))]
    dupes = sorted({n for n in names if names.count(n) > 1})
    assert not dupes, f"duplicate names in Flow 1: {dupes}"


# ---- DD-013: Flow diagrams generated from source (DEC-58) ----

def test_flow_document_is_current():
    assert f2m.main(["--check"]) == 0


def test_flow_document_covers_every_dd_flow():
    flows = f2m.load_flows()
    names = {p.name.replace(".flow-meta.xml", "") for p in f2m.FLOW_DIR.glob("DD_*.flow-meta.xml")}
    assert {f.api_name for f in flows} == names
    assert all(f.number != "?" for f in flows), "add the new Flow to FLOW_NUMBERS"
    text = f2m.DEFAULT_OUT.read_text(encoding="utf-8")
    for flow in flows:
        assert f"## {flow.api_name}" in text


def test_flow_diagrams_keep_every_element_and_connector():
    for flow in f2m.load_flows():
        nodes, start = f2m.group_lookups(flow)
        grouped = sum(len(n.members) - 1 for n in nodes.values() if n.members)
        assert len(nodes) + grouped == len(flow.nodes), flow.api_name
        assert start in nodes, flow.api_name
        diagram = f2m.mermaid(flow)  # raises if a connector points to a missing element
        assert diagram.count("\n  n_") >= len(nodes)
        reached, queue = set(), [start]
        while queue:
            name = queue.pop()
            if name in reached:
                continue
            reached.add(name)
            queue.extend(t for t, _, _ in nodes[name].edges)
        assert reached == set(nodes), f"{flow.api_name}: unreachable {set(nodes) - reached}"


def test_route_quote_lookups_are_grouped_not_dropped():
    flow = next(f for f in f2m.load_flows() if f.api_name == "DD_Route_Quote")
    nodes, _ = f2m.group_lookups(flow)
    group = [n for n in nodes.values() if n.members]
    assert group and all(n.obj == "Deal_Desk_Rule__mdt" for n in group)
    assert len(nodes) < len(flow.nodes)


def test_life_of_a_deal_names_every_flow_and_only_real_ones():
    flows = {f.api_name for f in f2m.load_flows(f2m.FLOW_DIR)}
    named = set(re.findall(r"DD_[A-Za-z_]+", f2m.LIFE_OF_A_DEAL))
    rule = "DD_Booked_Needs_Passed_Check"
    assert (ROOT / "salesforce/force-app/main/default/objects/Opportunity/validationRules"
            / f"{rule}.validationRule-meta.xml").exists()
    assert named - {rule} == flows
    assert "## Life of a deal" in f2m.render(f2m.load_flows(f2m.FLOW_DIR))
