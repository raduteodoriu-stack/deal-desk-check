"""DD-010 (DEC-62 A): month-end booking export for Finance, with a three-way reconciliation.

For one booking period (a calendar month of Booking_Date__c) it:
  1. queries the Booked opportunities in the org (one row per deal) and writes the Finance file
     out/finance/booking_export_<period>.csv: deal, account, booking date, Booked ARR, ACV, TCV,
     concession value, term and the ARR schedule (ARR_Y1..ARR_Y4, DD-002 ARR_y);
  2. asks the org for its own totals with an aggregate query (COUNT, SUM of Booked ARR and TCV);
  3. recomputes ARR_1, the ARR schedule and TCV for every deal from its quote with the DD-004 engine;
  4. writes reports/booking_recon_<period>.md: Salesforce total = export total = engine total, plus a
     per-deal table (Y1 = Booked ARR, schedule and TCV = engine). Exit code 1 if anything is off.

  5. (DD-011) with --pg, reads the same month from the dbt mart kpis.booking_recon in Postgres and adds it
     as a fourth column: Salesforce = export = engine = dbt mart. Without --pg the column says "not run".
Amounts are compared to the cent: they are copies of the same figures, so any difference is an error,
not rounding.

    python tools/sf/booking_export.py --period 2026-12 --target-org dd-dev
    python tools/sf/booking_export.py --period 2026-12 --target-org dd-dev --pg   # + dbt mart leg (DD-011)
    python tools/sf/booking_export.py --period 2026-12 --rows-json rows.json --agg-json agg.json   # offline

The rows and aggregate JSON are what `sf data query --json` returns, so an offline run replays a saved
query. Synthetic data only; the file carries the Finance user's name who booked (an internal user, not a
customer contact).
"""
from __future__ import annotations

import argparse
import calendar
import csv
import json
import subprocess
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dealdesk.models import Quote  # noqa: E402
from dealdesk.quote import contract_values  # noqa: E402
from dealdesk.rules import Rules, load_rules  # noqa: E402

RULES = ROOT / "rules" / "deal_desk_rules_v1.4.json"  # same rules the engine and DD-003 keys use
DEALS_DIR = ROOT / "tests" / "deals"
OUT_DIR = ROOT / "out" / "finance"
REPORT_DIR = ROOT / "reports"
YEARS = 4
ZERO = Decimal("0")

FIELDS = ["Deal_Id__c", "Name", "Account.Name", "Account.Account_Ref__c", "CloseDate", "Booking_Date__c",
          "Booked_By__r.Name", "Term_Months__c", "Booked_ARR__c", "ACV__c", "TCV__c", "Concession_Value__c"] + \
         [f"ARR_Y{y}__c" for y in range(1, YEARS + 1)]
EXPORT_COLUMNS = ["period", "deal_id", "opportunity", "account_ref", "account", "close_date", "booking_date",
                  "booked_by", "currency", "term_months", "booked_arr", "acv", "tcv", "concession_value"] + \
                 [f"arr_y{y}" for y in range(1, YEARS + 1)]


def period_bounds(period: str) -> tuple[str, str]:
    year, month = (int(x) for x in period.split("-"))
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"


def where(period: str) -> str:
    first, last = period_bounds(period)
    return f"Booking_Status__c = 'Booked' AND Booking_Date__c >= {first} AND Booking_Date__c <= {last}"


def rows_soql(period: str) -> str:
    return f"SELECT {', '.join(FIELDS)} FROM Opportunity WHERE {where(period)} ORDER BY Deal_Id__c"


def agg_soql(period: str) -> str:
    return f"SELECT COUNT(Id) n, SUM(Booked_ARR__c) arr, SUM(TCV__c) tcv FROM Opportunity WHERE {where(period)}"


def sf_query(soql: str, target_org: str) -> dict:
    cmd = ["sf", "data", "query", "--query", soql, "--target-org", target_org, "--json"]
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    data = json.loads(done.stdout or "{}")
    if done.returncode != 0 or data.get("status") != 0:
        raise SystemExit(f"sf data query failed: {data.get('message') or done.stderr.strip()}")
    return data


def _get(rec: dict, path: str):
    for part in path.split("."):
        rec = (rec or {}).get(part)
    return rec


def money(x) -> Optional[Decimal]:
    return None if x in (None, "") else Decimal(str(x)).quantize(Decimal("0.01"))


def fmt(x: Optional[Decimal]) -> str:
    return "" if x is None else f"{x:.2f}"


def eur(x: Optional[Decimal]) -> str:
    return "n/a" if x is None else f"€{x:,.2f}"


def export_rows(query: dict, period: str) -> list[dict]:
    rows = []
    for r in query["result"]["records"]:
        row = {"period": period, "deal_id": r.get("Deal_Id__c") or "", "opportunity": r.get("Name") or "",
               "account_ref": _get(r, "Account.Account_Ref__c") or "", "account": _get(r, "Account.Name") or "",
               "close_date": r.get("CloseDate") or "", "booking_date": r.get("Booking_Date__c") or "",
               "booked_by": _get(r, "Booked_By__r.Name") or "", "currency": "EUR",
               "term_months": "" if r.get("Term_Months__c") is None else str(int(r["Term_Months__c"])),
               "booked_arr": fmt(money(r.get("Booked_ARR__c"))), "acv": fmt(money(r.get("ACV__c"))),
               "tcv": fmt(money(r.get("TCV__c"))), "concession_value": fmt(money(r.get("Concession_Value__c")))}
        for y in range(1, YEARS + 1):
            row[f"arr_y{y}"] = fmt(money(r.get(f"ARR_Y{y}__c")))
        rows.append(row)
    return rows


@dataclass
class EngineFigures:
    booked_arr: Decimal
    schedule: list
    tcv: Decimal


def engine_figures(deal_id: str, rules: Rules, deals_dir: Path = DEALS_DIR) -> Optional[EngineFigures]:
    path = deals_dir / deal_id / "quote.json"
    if not path.exists():
        return None
    cv = contract_values(Quote.model_validate(json.loads(path.read_text(encoding="utf-8"))), rules)
    return EngineFigures(cv.booked_arr, list(cv.arr_schedule), cv.tcv)


@dataclass
class Recon:
    period: str
    sf_count: int
    sf_arr: Decimal
    sf_tcv: Decimal
    export_count: int
    export_arr: Decimal
    export_tcv: Decimal
    engine_arr: Optional[Decimal]
    engine_tcv: Optional[Decimal]
    dbt: Optional[dict] = None  # {"deals", "booked_arr", "tcv"} from kpis.booking_recon, None = not run
    deal_lines: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def reconcile(rows: list[dict], agg: dict, rules: Rules, period: str, deals_dir: Path = DEALS_DIR,
              dbt: Optional[dict] = None) -> Recon:
    a = (agg["result"]["records"] or [{}])[0]
    rec = Recon(period, int(a.get("n") or 0), money(a.get("arr")) or ZERO, money(a.get("tcv")) or ZERO,
                len(rows), sum((money(r["booked_arr"]) or ZERO for r in rows), ZERO),
                sum((money(r["tcv"]) or ZERO for r in rows), ZERO), ZERO, ZERO)
    if dbt is not None:
        rec.dbt = {"deals": int(dbt.get("deals") or 0), "booked_arr": money(dbt.get("booked_arr")) or ZERO,
                   "tcv": money(dbt.get("tcv")) or ZERO}
        if rec.dbt["deals"] != rec.sf_count:
            rec.problems.append(f"dbt mart counts {rec.dbt['deals']} booked deals, Salesforce {rec.sf_count}")
        if rec.dbt["booked_arr"] != rec.sf_arr:
            rec.problems.append(f"Σ Booked ARR: dbt mart {eur(rec.dbt['booked_arr'])} vs Salesforce {eur(rec.sf_arr)}")
        if rec.dbt["tcv"] != rec.sf_tcv:
            rec.problems.append(f"Σ TCV: dbt mart {eur(rec.dbt['tcv'])} vs Salesforce {eur(rec.sf_tcv)}")
    if rec.sf_count != rec.export_count:
        rec.problems.append(f"Salesforce counts {rec.sf_count} booked deals, the export has {rec.export_count}")
    if rec.sf_arr != rec.export_arr:
        rec.problems.append(f"Σ Booked ARR: Salesforce {eur(rec.sf_arr)} vs export {eur(rec.export_arr)}")
    if rec.sf_tcv != rec.export_tcv:
        rec.problems.append(f"Σ TCV: Salesforce {eur(rec.sf_tcv)} vs export {eur(rec.export_tcv)}")
    for r in rows:
        deal, arr, tcv = r["deal_id"], money(r["booked_arr"]), money(r["tcv"])
        sched = [money(r[f"arr_y{y}"]) for y in range(1, YEARS + 1)]
        sched = sched[:max([i + 1 for i, v in enumerate(sched) if v is not None], default=0)]
        notes = []
        if sched[:1] != [arr]:
            notes.append("ARR Y1 ≠ Booked ARR")
        eng = engine_figures(deal, rules, deals_dir)
        if eng is None:
            rec.engine_arr = rec.engine_tcv = None
            notes.append("no quote for the engine")
        else:
            if rec.engine_arr is not None:
                rec.engine_arr += eng.booked_arr
                rec.engine_tcv += eng.tcv
            if eng.booked_arr != arr:
                notes.append(f"engine ARR_1 {eur(eng.booked_arr)}")
            if eng.schedule != sched:
                notes.append("ARR schedule ≠ engine (" + ", ".join(fmt(x) for x in eng.schedule) + ")")
            if eng.tcv != tcv:
                notes.append(f"engine TCV {eur(eng.tcv)}")
        rec.deal_lines.append((r, notes))
        rec.problems += [f"{deal}: {n}" for n in notes]
    if rec.engine_arr is not None and rec.engine_arr != rec.export_arr:
        rec.problems.append(f"Σ Booked ARR: engine {eur(rec.engine_arr)} vs export {eur(rec.export_arr)}")
    return rec


def dbt_leg(period: str) -> dict:
    """The month's row of kpis.booking_recon (zeros when nothing was booked)."""
    from tools.analytics.load_raw import connect
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("select deals, booked_arr, tcv from kpis.booking_recon where period = %s", (period,))
            row = cur.fetchone()
    finally:
        conn.close()
    return {"deals": row[0], "booked_arr": str(row[1]), "tcv": str(row[2])} if row else \
        {"deals": 0, "booked_arr": "0", "tcv": "0"}


def write_export(rows: list[dict], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=EXPORT_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def render(rec: Recon, export_name: str, source: str) -> str:
    tick = lambda same: "✓" if same else "✗"  # noqa: E731
    first, last = period_bounds(rec.period)
    d = rec.dbt
    dbt_n, dbt_arr, dbt_tcv = (d["deals"], eur(d["booked_arr"]), eur(d["tcv"])) if d else ("not run",) * 3
    same_n = d is None or d["deals"] == rec.sf_count
    same_arr = d is None or d["booked_arr"] == rec.sf_arr
    same_tcv = d is None or d["tcv"] == rec.sf_tcv
    out = [f"# Booking reconciliation, {rec.period}", "",
           f"Booking period {first} to {last} (Booking Date). Source: {source}. Export: `{export_name}`. "
           "Generated by `tools/sf/booking_export.py` (DD-010, DEC-62 A).", "",
           f"**Result: {'RECONCILED' if rec.ok else 'NOT RECONCILED'}**", "",
           "Booked ARR = ARR of contract year 1 at full yearly rate (DD-002). TCV = recurring actually invoiced "
           "over the term plus one-offs (DD-002). ARR schedule = ARR per contract year (ARR_y).", "",
           "## Totals", "",
           "| Figure | Salesforce (aggregate query) | Export file | DD-004 engine (from the quotes) | dbt mart (Postgres) | Match |",
           "|---|---|---|---|---|---|",
           f"| Booked deals | {rec.sf_count} | {rec.export_count} | {rec.export_count if rec.engine_arr is not None else 'n/a'} | {dbt_n} | {tick(rec.sf_count == rec.export_count and same_n)} |",
           f"| Σ Booked ARR | {eur(rec.sf_arr)} | {eur(rec.export_arr)} | {eur(rec.engine_arr)} | {dbt_arr} | {tick(rec.sf_arr == rec.export_arr and rec.engine_arr in (None, rec.export_arr) and same_arr)} |",
           f"| Σ TCV | {eur(rec.sf_tcv)} | {eur(rec.export_tcv)} | {eur(rec.engine_tcv)} | {dbt_tcv} | {tick(rec.sf_tcv == rec.export_tcv and rec.engine_tcv in (None, rec.export_tcv) and same_tcv)} |",
           "", ("dbt mart = `kpis.booking_recon` (DD-011), built from the same org data by "
                "`extract_sf.py` → `load_raw.py` → `dbt build`; Salesforce rows only, the generated history "
                "never enters it." if d else "dbt mart column: run with `--pg` after `dbt build` (DD-011)."), "",
           "## Per deal", "",
           "| Deal | Booking date | Booked ARR | ARR schedule (Y1, Y2, ...) | TCV | Check |", "|---|---|---|---|---|---|"]
    for r, notes in rec.deal_lines:
        sched = ", ".join(r[f"arr_y{y}"] for y in range(1, YEARS + 1) if r[f"arr_y{y}"])
        out.append(f"| {r['deal_id']} | {r['booking_date']} | {eur(money(r['booked_arr']))} | {sched} | "
                   f"{eur(money(r['tcv']))} | {'✓' if not notes else '✗ ' + '; '.join(notes)} |")
    if not rec.deal_lines:
        out.append("| (no deals booked in this period) | | | | | |")
    if rec.problems:
        out += ["", "## Differences to resolve before close", ""] + [f"- {p}" for p in rec.problems]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--period", required=True, help="booking month, YYYY-MM")
    ap.add_argument("--target-org", default="dd-dev")
    ap.add_argument("--rows-json", type=Path, help="saved `sf data query --json` output of the rows query (offline)")
    ap.add_argument("--agg-json", type=Path, help="saved output of the aggregate query (offline)")
    ap.add_argument("--rules", type=Path, default=RULES)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--report-dir", type=Path, default=REPORT_DIR)
    ap.add_argument("--print-soql", action="store_true", help="print the two queries and stop")
    ap.add_argument("--pg", action="store_true", help="add the dbt mart leg from Postgres (kpis.booking_recon)")
    ap.add_argument("--dbt-json", type=Path, help="saved dbt mart row {deals, booked_arr, tcv} (offline)")
    args = ap.parse_args(argv)
    if args.print_soql:
        print(rows_soql(args.period))
        print(agg_soql(args.period))
        return 0
    if bool(args.rows_json) != bool(args.agg_json):
        ap.error("give both --rows-json and --agg-json, or neither")
    if args.rows_json:
        rows_q = json.loads(args.rows_json.read_text(encoding="utf-8"))
        agg_q = json.loads(args.agg_json.read_text(encoding="utf-8"))
        source = "saved query output"
    else:
        rows_q, agg_q = sf_query(rows_soql(args.period), args.target_org), sf_query(agg_soql(args.period), args.target_org)
        source = f"org `{args.target_org}`"
    rows = export_rows(rows_q, args.period)
    export = write_export(rows, args.out_dir / f"booking_export_{args.period}.csv")
    dbt = None
    if args.dbt_json:
        dbt = json.loads(args.dbt_json.read_text(encoding="utf-8"))
    elif args.pg:
        dbt = dbt_leg(args.period)
    rec = reconcile(rows, agg_q, load_rules(args.rules), args.period, dbt=dbt)
    report = args.report_dir / f"booking_recon_{args.period}.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render(rec, f"out/finance/{export.name}", source), encoding="utf-8")
    print(f"{export}: {len(rows)} rows\n{report}: {'RECONCILED' if rec.ok else 'NOT RECONCILED'}")
    for p in rec.problems:
        print("  -", p)
    return 0 if rec.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
