"""DD-011 (DEC-64 A): a generated 12-month history for the analytics layer, in Postgres only.

The Salesforce org holds 15 test deals, all from December 2026, so medians, P90s and trends have
nothing to work on. This script makes about 200 quotes, January to November 2026, so the dashboard
has eleven months of history before the real December deals.

What is real and what is drawn:
  * Real: every quote is one of the 30 DD-003 cases (15 QT quotes, 15 DL deals) with all its dates
    shifted to a new quote date and its quantities scaled. The DD-004 engine (rules v1.4, the same
    pin as the comparator) then decides validity, segment, N-rules, approvers, ARR, ACV and TCV.
    So routing and money are true rule results, not invented numbers.
  * Drawn (stated in ASSUMPTIONS below, fixed seed): when people act. Approver decision times,
    rejections, win rate, close date, first contract-check outcome, clearance and booking delays,
    and booking corrections.

Two patterns are planted on purpose, so the memo can show the dashboard finds them:
  1. From July 2026 the CFO decides in a fixed twice-weekly slot: the CFO step median drops from
     about 26 to about 11 business hours (K-01, K-02).
  2. Deals with a non-standard term (any N-rule) fail the first contract check more often (K-06).

Every row carries source = synthetic_history. The reconciliation leg reads only Salesforce rows.

    python tools/analytics/gen_history.py                 # writes data/analytics/history/*.csv
    python tools/analytics/gen_history.py --check         # regenerates in memory, compares with files
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import io
import json
import math
import random
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dealdesk.quote import add_months  # noqa: E402
from dealdesk.review import load_case, review_quote  # noqa: E402
from dealdesk.rules import load_rules  # noqa: E402
from tools.analytics.bizhours import MADRID, UTC, Calendar  # noqa: E402
from tools.analytics.schema import RAW, columns  # noqa: E402

ENGINE_RULES = ROOT / "rules" / "deal_desk_rules_v1.4.json"  # engine pin (same as comparator)
CAL_RULES = ROOT / "rules" / "deal_desk_rules_v1.7.json"      # holidays + send-back codes
TEMPLATES = [ROOT / "tests" / "deals", ROOT / "tests" / "quotes"]
OUT = ROOT / "data" / "analytics" / "history"
SOURCE = "synthetic_history"

ASSUMPTIONS = {
    "seed": 11,
    "first_day": "2026-01-05",
    "last_day": "2026-11-30",           # history ends before the real December deals
    "quotes_per_month": 18,
    "quantity_scale": [0.6, 1.6],       # credit and user quantities scaled within this range
    # approver step, business hours: lognormal median and spread (sigma)
    "step_hours": {"Deal Desk": [4, 0.6], "Finance": [10, 0.6], "CFO": [26, 0.5],
                   "CRO": [12, 0.6], "Legal": [20, 0.6]},
    "cfo_slot_from": "2026-07-01",      # planted pattern 1
    "cfo_slot_hours": [11, 0.4],
    "reject_p": {"Deal Desk": 0.06, "Finance": 0.05, "CFO": 0.08, "CRO": 0.05, "Legal": 0.15},
    "second_round_reject_p": 0.15,
    "resubmit_business_hours": [8, 24],
    "win_p": 0.75,
    "close_after_days": [3, 25],
    "first_check": {"standard": {"PASS": 0.65, "REVIEW": 0.24, "BLOCK": 0.11},   # planted pattern 2
                    "non_standard": {"PASS": 0.42, "REVIEW": 0.33, "BLOCK": 0.25}},
    "check_after_hours": [2, 20],
    "review_clear_business_days": [1, 4],
    "block_fix_business_days": [3, 10],
    "book_after_business_days": [0, 3],
    "correction_p": 0.05,
    "correction_after_days": [5, 80],
}

SEND_BACK_WEIGHTS = {"contract_correction_needed": 0.55, "opportunity_data_wrong": 0.25,
                     "missing_document": 0.15, "other": 0.05}
CLEAR_WEIGHTS = {"customer_amendment_pending": 0.2, "approved_post_signature": 0.35,
                 "extraction_error": 0.3, "policy_exception_cfo": 0.1, "other": 0.05}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---- helpers ------------------------------------------------------------------------------

def iso(t: dt.datetime | None) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z") if t else ""


def shift_dates(obj, days: int):
    """Every ISO date string in the quote/account moves by the same number of days."""
    if isinstance(obj, dict):
        return {k: shift_dates(v, days) for k, v in obj.items()}
    if isinstance(obj, list):
        return [shift_dates(v, days) for v in obj]
    if isinstance(obj, str) and DATE_RE.match(obj):
        return (dt.date.fromisoformat(obj) + dt.timedelta(days=days)).isoformat()
    return obj


def scale_lines(quote: dict, rnd: random.Random, lo: float, hi: float) -> None:
    """Scale credit and user quantities; keep net = qty x applicable list x (1 - discount)."""
    f = rnd.uniform(lo, hi)
    for ln in quote["lines"]:
        if ln.get("bonus"):
            continue
        sku = ln["sku"]
        if sku.endswith("-USER") or sku.startswith("CMP-"):
            q = Decimal(str(ln["quantity"]))
            new_q = max(Decimal(1), (q * Decimal(str(f))).quantize(Decimal(1)))
            if sku.startswith("CMP-"):
                new_q = (new_q / 1000).quantize(Decimal(1)) * 1000 or Decimal(1000)
            disc = Decimal(str(ln.get("discount_pct") or "0"))
            net = new_q * Decimal(ln["applicable_list"]) * (1 - disc / 100)
            ln["quantity"] = int(new_q)
            ln["net_amount"] = f"{net.quantize(Decimal('0.01'))}"


def lognormal_hours(rnd: random.Random, median: float, sigma: float) -> float:
    return round(max(0.25, median * math.exp(rnd.gauss(0, sigma))), 2)


def pick(rnd: random.Random, weights: dict[str, float]) -> str:
    return rnd.choices(list(weights), weights=list(weights.values()))[0]


def at_business_time(rnd: random.Random, d: dt.date) -> dt.datetime:
    minutes = rnd.randint(0, 8 * 60)
    return (dt.datetime.combine(d, dt.time(9, 0), MADRID) + dt.timedelta(minutes=minutes)).astimezone(UTC)


def quote_dates(rnd: random.Random, cal: Calendar, first: dt.date, last: dt.date, per_month: int) -> list[dt.date]:
    out: list[dt.date] = []
    month = dt.date(first.year, first.month, 1)
    while month <= last:
        nxt = dt.date(month.year + month.month // 12, month.month % 12 + 1, 1)
        days = [month + dt.timedelta(n) for n in range((nxt - month).days)]
        days = [d for d in days if first <= d <= last - dt.timedelta(days=10) and cal.is_business_day(d)]
        out += sorted(rnd.choice(days) for _ in range(per_month)) if days else []
        month = nxt
    return out


def templates() -> list:
    cases = []
    for d in TEMPLATES:
        cases += [load_case(p) for p in sorted(d.iterdir()) if (p.is_dir() and (p / "quote.json").exists())
                  or (p.suffix == ".json" and p.is_file())]
    return cases


# ---- the generator --------------------------------------------------------------------------

def generate(a: dict = ASSUMPTIONS) -> dict[str, list[dict]]:
    rnd = random.Random(a["seed"])
    rules = load_rules(ENGINE_RULES)
    raw_cal = json.loads(CAL_RULES.read_text(encoding="utf-8"))
    cal = Calendar.from_rules(raw_cal)
    first, last = dt.date.fromisoformat(a["first_day"]), dt.date.fromisoformat(a["last_day"])
    end_of_history = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(0), MADRID).astimezone(UTC)
    cfo_slot_from = dt.date.fromisoformat(a["cfo_slot_from"])
    tpl = templates()
    family = {p["sku"]: p for p in rules.raw["price_book"]}
    a08 = _a08(rules)

    rows: dict[str, list[dict]] = {t: [] for t in RAW}
    for p in rules.raw["price_book"]:
        rows["product"].append({"product_id": f"H-P-{p['sku']}", "sku": p["sku"], "name": p["name"],
                                "line_type": p["line_type"], "family": p["family"]})

    for n, qdate in enumerate(quote_dates(rnd, cal, first, last, a["quotes_per_month"]), start=1):
        case = rnd.choice(tpl)
        delta = (qdate - dt.date.fromisoformat(case.quote["quote_date"])).days
        quote, account = shift_dates(copy.deepcopy(case.quote), delta), shift_dates(copy.deepcopy(case.account), delta)
        if dt.date.fromisoformat(case.quote["end_date"]) == add_months(
                dt.date.fromisoformat(case.quote["start_date"]), case.quote["term_months"]) - dt.timedelta(days=1):
            start = dt.date.fromisoformat(quote["start_date"])  # keep Q-01 true after the shift
            quote["end_date"] = (add_months(start, quote["term_months"]) - dt.timedelta(days=1)).isoformat()
        scale_lines(quote, rnd, *a["quantity_scale"])
        hid = f"H{n:03d}"
        quote["quote_number"] = f"Q-H-{n:04d}"
        account["account_ref"] = quote["account_ref"] = f"ACC-{hid}"
        for c in account.get("contracts", []):
            c["account_ref"] = account["account_ref"]
        res = review_quote(quote, account, rules)

        acc_id, opp_id, q_id = f"H-ACC-{n:03d}", f"H-OPP-{n:03d}", f"H-Q-{n:03d}"
        rows["account"].append({"account_id": acc_id, "account_ref": account["account_ref"],
                                "name": f"{account.get('legal_name') or 'Account'} [{hid}]",
                                "country": account.get("country") or "", "academic_verified":
                                str(bool(account.get("academic_verified"))).lower()})
        for ln in quote["lines"]:
            p = family.get(ln["sku"], {})
            rows["quote_line"].append({
                "line_id": f"H-QL-{n:03d}-{ln['line_no']}", "quote_id": q_id, "line_no": ln["line_no"],
                "sku": ln["sku"], "family": p.get("family", ""),
                "line_kind": "bonus" if ln.get("bonus") else p.get("line_type", ""),
                "contract_year": ln["contract_year"], "quantity": ln["quantity"],
                "list_price": ln["list_price"], "applicable_list": ln["applicable_list"],
                "discount_pct": ln.get("discount_pct") or "0", "net_amount": ln["net_amount"],
                "bonus": str(bool(ln.get("bonus"))).lower(), "free_months": ln.get("free_months") or 0})

        created = at_business_time(rnd, qdate)
        reasons = "; ".join(f"{ap.role}: {', '.join(ap.rules)}" for ap in res.approvers)
        quote_row = {"quote_id": q_id, "opportunity_id": opp_id, "account_id": acc_id, "quote_key": f"QK-{hid}",
                     "quote_number": quote["quote_number"], "status": "", "quote_date": qdate.isoformat(),
                     "created_at": iso(created), "deal_type": quote["deal_type"], "segment": res.segment or "",
                     "term_months": quote["term_months"], "payment_terms_days": quote["payment_terms_days"],
                     "required_approvers": ";".join(ap.role for ap in res.approvers),
                     "approval_reasons": reasons, "blocking_rule": ";".join(b.rule for b in res.blocking)}
        opp = {"opportunity_id": opp_id, "deal_id": f"DL-{hid}", "account_id": acc_id,
               "name": f"{account.get('legal_name') or 'Deal'} {qdate:%Y-%m}", "stage": "Proposal",
               "close_date": "", "booking_status": "Not Ready", "booking_date": "", "queue_entered_at": "",
               "booked_by": "", "booked_arr": res.booked_arr or "", "acv": res.acv or "", "tcv": res.tcv or "",
               "concession_value": res.concession_value or "", "term_months": quote["term_months"]}
        sched = res.arr_schedule or []
        for y in range(1, 5):
            opp[f"arr_y{y}"] = sched[y - 1] if y <= len(sched) else ""
        rows["opportunity"].append(opp)
        rows["quote"].append(quote_row)

        if not res.valid:  # engine blocks it: stays Draft, never submitted (Q-rule)
            quote_row["status"] = "Draft"
            continue

        # ---- approvals -------------------------------------------------------------------
        submitted = cal.add_hours(created, rnd.uniform(0, 4))
        final_at, approved = submitted, True
        roles = [ap for ap in res.approvers]
        rnd_no = 0
        while roles:
            rnd_no += 1
            decisions = []
            for ap in roles:
                med, sig = a["step_hours"][ap.role]
                if ap.role == "CFO" and submitted.astimezone(MADRID).date() >= cfo_slot_from:
                    med, sig = a["cfo_slot_hours"]
                hours = lognormal_hours(rnd, med, sig)
                p_rej = a["reject_p"][ap.role] if rnd_no == 1 else a["second_round_reject_p"] / len(roles)
                decisions.append((ap, cal.add_hours(submitted, hours), rnd.random() < p_rej))
            first_reject = min((d for d in decisions if d[2]), key=lambda d: d[1], default=None)
            cut = first_reject[1] if first_reject else None
            for k, (ap, when, rej) in enumerate(decisions, start=1):
                if cut is not None and when > cut:  # still open when the quote went back: superseded
                    status, decided = "Superseded", None
                else:
                    status, decided = ("Rejected" if rej else "Approved"), when
                rows["quote_approval"].append({
                    "approval_id": f"H-QA-{n:03d}-{rnd_no}-{k}", "quote_id": q_id, "role": ap.role,
                    "rules": ";".join(ap.rules), "status": status, "submitted_at": iso(submitted),
                    "decided_at": iso(decided), "target_business_days": a08[ap.role]})
            if not first_reject:
                final_at = max(d[1] for d in decisions)
                break
            if rnd_no == 2:  # second rejection: the AE drops the quote
                approved, final_at = False, first_reject[1]
                break
            submitted = cal.add_hours(first_reject[1], rnd.uniform(*a["resubmit_business_hours"]))
        if final_at > end_of_history:
            quote_row["status"] = "In Review"
            continue
        quote_row["status"] = "Approved" if approved else "Rejected"
        if not approved:
            continue

        # ---- win and booking ---------------------------------------------------------------
        close_day = final_at.astimezone(MADRID).date() + dt.timedelta(days=rnd.randint(*a["close_after_days"]))
        if close_day > last:
            continue
        if rnd.random() >= a["win_p"]:
            opp.update(stage="Closed Lost", close_date=close_day.isoformat())
            continue
        queued = at_business_time(rnd, close_day)
        opp.update(stage="Closed Won", close_date=close_day.isoformat(), queue_entered_at=iso(queued),
                   booking_status="Checking")
        events: list[tuple[str, str, str, str, dt.datetime]] = [("Not Ready", "Checking", "", "", queued)]
        mix = a["first_check"]["non_standard" if res.non_standard_terms else "standard"]
        outcome = pick(rnd, mix)
        run_at = queued + dt.timedelta(hours=rnd.uniform(*a["check_after_hours"]))
        checks = [{"outcome": outcome, "run_at": run_at, "cleared_at": None,
                   "failed": "" if outcome == "PASS" else rnd.choice(["C-08", "C-10", "C-05", "C-19", "C-20", "C-02"])}]
        status, t = "Checking", run_at
        if outcome == "PASS":
            events.append((status, "Ready to Book", "", "PASS", t))
            ready = t
        elif outcome == "REVIEW":
            events.append((status, "Review", "", "REVIEW", t))
            cleared = cal.add_hours(t, 9 * rnd.randint(*a["review_clear_business_days"]))
            checks[0]["cleared_at"] = cleared
            events.append(("Review", "Ready to Book", pick(rnd, CLEAR_WEIGHTS), "REVIEW", cleared))
            ready = cleared
        else:
            events.append((status, "Blocked", "", "BLOCK", t))
            sent = cal.add_hours(t, rnd.uniform(1, 9))
            events.append(("Blocked", "Sent Back", pick(rnd, SEND_BACK_WEIGHTS), "BLOCK", sent))
            fixed = cal.add_hours(sent, 9 * rnd.randint(*a["block_fix_business_days"]))
            events.append(("Sent Back", "Checking", "", "BLOCK", fixed))
            rerun = fixed + dt.timedelta(hours=rnd.uniform(*a["check_after_hours"]))
            checks.append({"outcome": "PASS", "run_at": rerun, "cleared_at": None, "failed": ""})
            events.append(("Checking", "Ready to Book", "", "PASS", rerun))
            ready = rerun
        booked_at = cal.add_hours(ready, 9 * rnd.randint(*a["book_after_business_days"]) + rnd.uniform(0, 8))
        if booked_at <= end_of_history:
            events.append(("Ready to Book", "Booked", "", checks[-1]["outcome"], booked_at))
            opp.update(booking_date=booked_at.astimezone(MADRID).date().isoformat(), booked_by="Finance (history)")
            if rnd.random() < a["correction_p"]:
                corr = booked_at + dt.timedelta(days=rnd.randint(*a["correction_after_days"]))
                if corr <= end_of_history:
                    events.append(("Booked", "Review", "booking_correction", checks[-1]["outcome"], corr))
                    rebook = cal.add_hours(corr, 9 * rnd.randint(1, 3))
                    if rebook <= end_of_history:
                        events.append(("Review", "Booked", "", checks[-1]["outcome"], rebook))
        events = [e for e in events if e[4] <= end_of_history]
        checks = [c for c in checks if c["run_at"] <= end_of_history]
        opp["booking_status"] = events[-1][1]
        for k, c in enumerate(checks, start=1):
            rows["contract_check"].append({
                "check_id": f"H-CC-{n:03d}-{k}", "check_key": f"CK-{hid}-{k}", "opportunity_id": opp_id,
                "outcome": c["outcome"], "run_at": iso(c["run_at"]), "is_latest": str(k == len(checks)).lower(),
                "is_cleared": str(bool(c["cleared_at"] and c["cleared_at"] <= end_of_history)).lower(),
                "cleared_at": iso(c["cleared_at"]) if c["cleared_at"] and c["cleared_at"] <= end_of_history else "",
                "failed_rules": c["failed"]})
        for k, (frm, to, code, chk, when) in enumerate(events, start=1):
            rows["booking_event"].append({
                "event_id": f"H-BE-{n:03d}-{k}", "opportunity_id": opp_id, "from_status": frm, "to_status": to,
                "reason_code": code, "check_outcome": chk, "booked_arr": opp["booked_arr"], "event_at": iso(when)})

    for table, rs in rows.items():
        for r in rs:
            r["source"] = SOURCE
    return rows


def _a08(rules) -> dict[str, int]:
    return next(x for x in rules.raw["approval_rules"] if x["id"] == "A-08")["targets_business_days"]


def to_csv(table: str, rs: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns(table), lineterminator="\n")
    w.writeheader()
    for r in rs:
        w.writerow({c: r.get(c, "") for c in columns(table)})
    return buf.getvalue()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--check", action="store_true", help="fail if the committed CSVs differ from a fresh run")
    args = ap.parse_args(argv)
    rows = generate()
    bad = 0
    args.out.mkdir(parents=True, exist_ok=True)
    for table, rs in rows.items():
        text, path = to_csv(table, rs), args.out / f"{table}.csv"
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                print(f"DIFFERS {path}")
                bad += 1
        else:
            path.write_text(text, encoding="utf-8")
        print(f"{table:15s} {len(rs):5d} rows")
    if not args.check:
        (args.out / "assumptions.json").write_text(json.dumps(ASSUMPTIONS, indent=2) + "\n", encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
