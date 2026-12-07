"""DD-011 analytics: extract, generated history, business hours, seeds, rules v1.7, dbt project shape and
the fourth reconciliation leg. Offline: no org, no Postgres (dbt's own tests run in `dbt build`)."""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
import statistics
from pathlib import Path

import pytest

from tools.analytics import extract_sf, gen_history, load_raw, rules_to_seeds
from tools.analytics.bizhours import UTC, Calendar
from tools.analytics.schema import RAW, columns, soql
from tools.sf import booking_export as bx

ROOT = Path(__file__).resolve().parents[1]
HIST = ROOT / "data" / "analytics" / "history"
FIX = ROOT / "tests" / "fixtures" / "analytics" / "sf"
REPORTING = ROOT / "reporting"
V16 = json.loads((ROOT / "rules" / "deal_desk_rules_v1.6.json").read_text(encoding="utf-8"))
V17 = json.loads((ROOT / "rules" / "deal_desk_rules_v1.7.json").read_text(encoding="utf-8"))


def read(table: str, base: Path = HIST) -> list[dict]:
    with (base / f"{table}.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------- rules v1.7 (DEC-66 A)

def test_v17_only_adds_the_k08_definitions():
    assert V17["rules_version"] == "1.7" and V17["change_log"][-1]["version"] == "1.7"
    a, b = dict(V16), dict(V17)
    for d in (a, b):
        d.pop("rules_version"), d.pop("change_log"), d.pop("definitions")
    assert a == b, "v1.7 may only change definitions"
    added = set(V17["definitions"]) - set(V16["definitions"])
    assert added == {"queue_entered_at", "days_to_book"}
    assert all(V17["definitions"][k] == v for k, v in V16["definitions"].items())
    assert "DEC-66" in V17["change_log"][-1]["reason"]


def test_policy_md_k08_matches_v17():
    md = (ROOT / "docs" / "cards" / "DD-002_deal_desk_policy_v1.md").read_text(encoding="utf-8")
    row = next(line for line in md.splitlines() if line.startswith("| K-08 |"))
    assert "Closed Won" in row and "booking date" in row and "close date" not in row.lower().replace("not the close date", "")
    assert "v1.7" in md


# ---------------------------------------------------------------- business hours

CASES = [  # same cases as reporting/tests/assert_business_hours_cases.sql
    ("2026-03-10T09:00", "2026-03-10T11:30", 2.5),
    ("2026-04-02T15:00", "2026-04-06T09:00", 3.0),   # Thu 17:00 Madrid, Good Friday holiday, Mon 11:00
    ("2026-03-13T15:00", "2026-03-16T09:00", 3.0),   # weekend
    ("2026-03-10T05:00", "2026-03-10T20:00", 9.0),
    ("2026-07-07T07:00", "2026-07-07T16:00", 9.0),   # summer time
]


@pytest.mark.parametrize("a,b,hours", CASES)
def test_business_hours_cases(a, b, hours):
    cal = Calendar.from_rules(V17)
    ta, tb = (dt.datetime.fromisoformat(x).replace(tzinfo=UTC) for x in (a, b))
    assert cal.hours_between(ta, tb) == pytest.approx(hours)


def test_add_hours_is_the_inverse_of_hours_between():
    cal = Calendar.from_rules(V17)
    start = dt.datetime(2026, 12, 4, 16, 30, tzinfo=UTC)  # Fri 17:30 Madrid, Mon 7 Dec, Tue 8 Dec holiday
    for h in (0.5, 3, 9, 20, 41):
        assert cal.hours_between(start, cal.add_hours(start, h)) == pytest.approx(h)
    assert cal.add_hours(start, 1).date() == dt.date(2026, 12, 7)


def test_sql_and_python_business_hour_cases_are_the_same():
    sql = (REPORTING / "tests" / "assert_business_hours_cases.sql").read_text(encoding="utf-8")
    found = re.findall(r"timestamptz '(\S+) (\S+)\+00', timestamptz '(\S+) (\S+)\+00', ([\d.]+)", sql)
    assert [(f"{a}T{b}", f"{c}T{d}", float(h)) for a, b, c, d, h in found] == CASES


def test_holiday_seed_matches_the_rules():
    seed = (REPORTING / "seeds" / "es_holidays.csv").read_text(encoding="utf-8")
    assert seed == rules_to_seeds.seed_text(), "run tools/analytics/rules_to_seeds.py"


# ---------------------------------------------------------------- raw schema and Salesforce extract

def test_raw_soql_uses_fields_that_exist_in_the_org_source():
    objects = ROOT / "salesforce" / "force-app" / "main" / "default" / "objects"
    for table, spec in RAW.items():
        for path in spec["fields"].values():
            field = path.split(".")[-1] if "." in path and not path.endswith("__r.Name") else path
            if path.endswith("__c") and "." not in path:
                assert (objects / spec["sobject"] / "fields" / f"{path}.field-meta.xml").exists(), (table, path)
            elif "." in path and field.endswith("__c"):
                parent = path.split(".")[0]
                assert (objects / parent / "fields" / f"{field}.field-meta.xml").exists(), (table, path)
        assert soql(table).startswith("SELECT ")


def test_extract_flattens_a_replayed_query(tmp_path):
    assert extract_sf.main(["--replay-dir", str(FIX), "--out", str(tmp_path)]) == 0
    opp = read("opportunity", tmp_path)
    assert len(opp) == 15 and list(opp[0]) == columns("opportunity")
    dl01 = next(r for r in opp if r["deal_id"] == "DL-01")
    assert dl01["booking_status"] == "Booked" and dl01["booked_by"] == "Finance User" and dl01["arr_y4"] == ""
    assert {r["source"] for t in RAW for r in read(t, tmp_path)} == {"salesforce"}
    line = read("quote_line", tmp_path)[0]
    assert line["family"] == "platform" and line["bonus"] == "false"


def test_fixture_booked_totals_are_the_december_export():
    opp = [r for r in read_fixture_opps() if r["Booking_Status__c"] == "Booked"]
    assert len(opp) == 5
    assert round(sum(r["Booked_ARR__c"] for r in opp), 2) == 310232.00
    assert round(sum(r["TCV__c"] for r in opp), 2) == 851144.00


def read_fixture_opps() -> list[dict]:
    return json.loads((FIX / "opportunity.json").read_text(encoding="utf-8"))["result"]["records"]


def test_load_ddl_is_all_text_with_a_source_column():
    for t in RAW:
        ddl = load_raw.ddl(t)
        assert ddl.startswith(f"create table if not exists raw.{t} (") and '"source" text' in ddl
        assert ddl.count(" text") == len(columns(t))


# ---------------------------------------------------------------- generated history (DEC-64 A)

def test_history_files_are_reproducible():
    fresh = gen_history.generate()
    for t in RAW:
        assert gen_history.to_csv(t, fresh[t]) == (HIST / f"{t}.csv").read_text(encoding="utf-8"), t


def test_history_is_labelled_and_inside_its_window():
    for t in RAW:
        rows = read(t)
        assert rows and {r["source"] for r in rows} == {"synthetic_history"}, t
        assert list(rows[0]) == columns(t)
    for r in read("quote"):
        assert "2026-01-01" <= r["quote_date"] <= "2026-11-30"
    for r in read("booking_event"):
        assert r["event_at"] < "2026-12-01"
    assert 180 <= len(read("quote")) <= 220


def test_history_money_comes_from_the_engine():
    """Every valid history quote's opportunity carries the engine's Booked ARR and TCV; invalid ones none."""
    quotes = {q["opportunity_id"]: q for q in read("quote")}
    for o in read("opportunity"):
        valid = not quotes[o["opportunity_id"]]["blocking_rule"]
        assert bool(o["booked_arr"]) == valid and bool(o["tcv"]) == valid
        if valid:
            assert o["arr_y1"] == o["booked_arr"]


def test_planted_pattern_1_cfo_slot_from_july():
    steps = [a for a in read("quote_approval") if a["role"] == "CFO" and a["decided_at"]]
    cal = Calendar.from_rules(V17)

    def hours(a):
        return cal.hours_between(*(dt.datetime.fromisoformat(a[k].replace("Z", "+00:00"))
                                   for k in ("submitted_at", "decided_at")))
    before = [hours(a) for a in steps if a["submitted_at"] < "2026-07-01"]
    after = [hours(a) for a in steps if a["submitted_at"] >= "2026-07-01"]
    assert statistics.median(before) > 20 and statistics.median(after) < 14


def test_planted_pattern_2_non_standard_deals_fail_the_first_check_more():
    quotes = {q["opportunity_id"]: q for q in read("quote")}
    first = {}
    for c in sorted(read("contract_check"), key=lambda c: c["run_at"]):
        first.setdefault(c["opportunity_id"], c["outcome"])
    ns = [o for oid, o in first.items() if re.search(r"N-\d{2}", quotes[oid]["approval_reasons"])]
    std = [o for oid, o in first.items() if not re.search(r"N-\d{2}", quotes[oid]["approval_reasons"])]
    block = lambda xs: sum(x == "BLOCK" for x in xs) / len(xs)  # noqa: E731
    assert block(ns) > 2 * block(std)


def test_history_booking_events_follow_the_queue():
    allowed = {("Not Ready", "Checking"), ("Checking", "Ready to Book"), ("Checking", "Review"),
               ("Checking", "Blocked"), ("Review", "Ready to Book"), ("Blocked", "Sent Back"),
               ("Sent Back", "Checking"), ("Ready to Book", "Booked"), ("Booked", "Review"), ("Review", "Booked")}
    codes = set(V17["contract_checks"]["send_back_reason_codes"])
    for e in read("booking_event"):
        assert (e["from_status"], e["to_status"]) in allowed, e
        if e["to_status"] == "Sent Back":
            assert e["reason_code"] in codes


# ---------------------------------------------------------------- dbt project

def test_dbt_sources_match_the_raw_schema():
    src = (REPORTING / "models" / "staging" / "_sources.yml").read_text(encoding="utf-8")
    assert re.findall(r"- name: (\w+)", src.split("tables:")[1]) == list(RAW)
    stg = {"account": "accounts", "product": "products", "opportunity": "opportunities", "quote": "quotes",
           "quote_line": "quote_lines", "quote_approval": "quote_approvals", "contract_check": "contract_checks",
           "booking_event": "booking_events"}
    for t, name in stg.items():
        sql = (REPORTING / "models" / "staging" / f"stg_{name}.sql").read_text(encoding="utf-8")
        assert f"source('raw', '{t}')" in sql, t


def test_every_kpi_k01_to_k08_has_a_model():
    names = {p.stem for p in (REPORTING / "models" / "kpis").glob("*.sql")}
    for n in range(1, 9):
        assert any(x.startswith(f"k0{n}_") for x in names), f"K-0{n}"
    assert "booking_recon" in names and "kpi_summary" in names


def test_reconciliation_reads_salesforce_rows_only():
    sql = (REPORTING / "models" / "kpis" / "booking_recon.sql").read_text(encoding="utf-8")
    assert "source = '{{ var(\"sf_source\") }}'" in sql
    assert "sf_source: salesforce" in (REPORTING / "dbt_project.yml").read_text(encoding="utf-8")


def test_no_secret_in_profiles_or_compose():
    prof = (REPORTING / "profiles.yml").read_text(encoding="utf-8")
    assert "env_var('DD_PG_PASSWORD')" in prof and not re.search(r"password:\s*[^\s\"{]", prof)
    compose = (REPORTING / "docker" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${DD_PG_PASSWORD" in compose and "${SUPERSET_SECRET_KEY" in compose
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for var in ("DD_PG_PASSWORD", "SUPERSET_SECRET_KEY", "SUPERSET_ADMIN_PASSWORD"):
        assert re.search(rf"^{var}=\s*$", example, re.M), var


# ---------------------------------------------------------------- fourth reconciliation leg

def _recon(tmp_path, dbt: dict | None):
    from tests.test_booking import sf_agg, sf_rows
    deals = ["DL-01", "DL-02", "DL-03"]
    (tmp_path / "r.json").write_text(json.dumps(sf_rows(deals)))
    (tmp_path / "a.json").write_text(json.dumps(sf_agg(deals)))
    args = ["--period", "2026-12", "--rows-json", str(tmp_path / "r.json"), "--agg-json", str(tmp_path / "a.json"),
            "--out-dir", str(tmp_path / "o"), "--report-dir", str(tmp_path / "rep")]
    if dbt is not None:
        (tmp_path / "d.json").write_text(json.dumps(dbt))
        args += ["--dbt-json", str(tmp_path / "d.json")]
    code = bx.main(args)
    return code, (tmp_path / "rep" / "booking_recon_2026-12.md").read_text(encoding="utf-8")


def test_dbt_leg_that_matches_reconciles(tmp_path):
    code, rep = _recon(tmp_path, {"deals": 3, "booked_arr": "223852.00", "tcv": "702624.00"})
    assert code == 0, rep
    assert "| Σ Booked ARR | €223,852.00 | €223,852.00 | €223,852.00 | €223,852.00 | ✓ |" in rep


def test_dbt_leg_that_differs_is_caught(tmp_path):
    code, rep = _recon(tmp_path, {"deals": 2, "booked_arr": "177852.00", "tcv": "702624.00"})
    assert code == 1 and "dbt mart counts 2 booked deals, Salesforce 3" in rep
    assert "Σ Booked ARR: dbt mart €177,852.00 vs Salesforce €223,852.00" in rep
