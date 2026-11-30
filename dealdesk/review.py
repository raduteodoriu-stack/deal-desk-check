"""DD-004: quote review, one quote or a batch.

    python -m dealdesk.review tests/deals/DL-01/quote.json --rules rules/deal_desk_rules_v1.4.json
    python -m dealdesk.review --batch tests/deals tests/quotes --rules rules/deal_desk_rules_v1.4.json --csv out.csv

The single-quote form prints quote_review_result/v1 as JSON. The batch form
writes one CSV row per quote (the file the DD-005 Flow parity check reads).
Both append every Q-11 / Q-12 warning to records/discount_warnings.csv.
No network and no Salesforce calls.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .approvals import add_deal_size_and_deal_desk, approver_list, detect_non_standard
from .models import Account, Quote, QuoteReviewResult
from .quote import bind_contract, contract_values, money, validate
from .rules import Rules, RulesError, load_rules

DISCOUNT_CSV_COLUMNS = [
    "run_time", "quote_number", "quote_version", "line", "sku", "discount_pct",
    "expected_net", "stated_net", "difference", "discount_approved_by",
    "cpq_approval_ref", "warnings", "rules_version",
]
BATCH_CSV_COLUMNS = [
    "case_id", "quote_number", "version", "rules_version", "valid", "blocking_rules",
    "warnings", "approvers", "segment", "booked_arr", "acv", "tcv",
    "concession_value", "arr_schedule", "discount_warning_lines",
]


class InputError(Exception):
    """A quote or account file can't be read."""


# ---- core -------------------------------------------------------------------------

def review_quote(quote: Quote | dict, account: Account | dict, rules: Rules) -> QuoteReviewResult:
    """Pure function: quote + account + rules -> quote_review_result/v1. Writes nothing."""
    if isinstance(quote, dict) or isinstance(account, dict):
        try:
            quote = quote if isinstance(quote, Quote) else Quote.model_validate(quote)
            account = account if isinstance(account, Account) else Account.model_validate(account)
        except ValidationError as exc:
            return _invalid_input(quote, rules, exc)

    binding = bind_contract(quote, account, rules)
    v = validate(quote, account, rules, binding)
    values = contract_values(quote, rules)
    routing = detect_non_standard(quote, rules, binding, values)

    blocking = list(v.blocking) + list(routing.not_allowed)
    valid = not blocking
    approvers: list[dict] = []
    if valid:
        add_deal_size_and_deal_desk(routing, rules, values)
        approvers = approver_list(routing, rules)

    def fig(x):  # invalid quotes carry no totals (DEC-24 decision 3)
        return money(x) if valid else None

    return QuoteReviewResult(
        quote_number=quote.quote_number,
        version=quote.version,
        rules_version=rules.version,
        valid=valid,
        blocking=[{"rule": r, "message": m} for r, m in blocking],
        warnings=[{"rule": r, "message": m} for r, m in v.warnings],
        discount_checks=v.discount_checks,
        segment=binding.segment,
        arr_schedule=[money(a) for a in values.arr_schedule] if valid else None,
        booked_arr=fig(values.booked_arr),
        step_ups=[money(s) for s in values.step_ups] if valid else None,
        acv=fig(values.acv),
        tcv=fig(values.tcv),
        concession_value=fig(values.concession_value),
        concessions=values.concessions if valid else [],
        non_standard_terms=[{"rule": r, "detail": d} for r, d in routing.non_standard],
        approvers=approvers,
        not_allowed=[{"rule": r, "message": m} for r, m in routing.not_allowed],
    )


def _invalid_input(quote: Any, rules: Rules, exc: ValidationError) -> QuoteReviewResult:
    fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
    q = quote if isinstance(quote, dict) else {}
    return QuoteReviewResult(
        quote_number=str(q.get("quote_number", "?")), version=int(q.get("version") or 0),
        rules_version=rules.version, valid=False,
        blocking=[{"rule": "input", "message": f"required field missing or malformed: {', '.join(fields)}"}],
        warnings=[], discount_checks=[], segment=None, arr_schedule=None, booked_arr=None,
        step_ups=None, acv=None, tcv=None, concession_value=None, concessions=[],
        non_standard_terms=[], approvers=[], not_allowed=[],
    )


# ---- key formats (tests/README.md) ---------------------------------------------------

def format_approvers(result: QuoteReviewResult) -> str:
    if not result.valid:
        return "none (not routed)"
    if not result.approvers:
        return "none"
    return " | ".join(f"{a.role} [{' '.join(a.rules)}]" for a in result.approvers)


def format_warnings(result: QuoteReviewResult) -> str:
    out = []
    for dc in result.discount_checks:
        out += [f"{w}:{dc.line}" for w in dc.warnings]
    other = [w.rule for w in result.warnings if w.rule not in ("Q-11", "Q-12")]
    return ";".join(sorted(out + other, key=_warn_key))


def _warn_key(w: str) -> tuple[str, int]:
    rule, _, line = w.partition(":")
    return (rule, int(line) if line.isdigit() else 0)


# ---- files ------------------------------------------------------------------------

@dataclass
class Case:
    case_id: str
    quote: dict
    account: dict
    rules_version: str | None


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InputError(f"can't read {path}: {exc}") from exc


def load_case(path: str | Path) -> Case:
    """A deal folder (quote.json + account.json), a deal's quote.json, or a quote-only case file."""
    p = Path(path)
    if p.is_dir():
        p = p / "quote.json"
    data = _read_json(p)
    if "quote" in data and "account" in data:  # quote-only case: {case_id, rules_version, quote, account}
        return Case(data.get("case_id", p.stem), data["quote"], data["account"], data.get("rules_version"))
    account = _read_json(p.parent / "account.json")
    return Case(p.parent.name, data, account, None)


def discover_cases(dirs: list[str | Path]) -> list[Path]:
    out: list[Path] = []
    for d in dirs:
        d = Path(d)
        if not d.is_dir():
            raise InputError(f"not a directory: {d}")
        out += sorted(x for x in d.iterdir() if x.is_dir() and (x / "quote.json").is_file())
        out += sorted(x for x in d.glob("*.json") if x.is_file())
    return out


def append_discount_warnings(result: QuoteReviewResult, records_dir: str | Path, run_time: str) -> int:
    """Append every Q-11 / Q-12 warning to records/discount_warnings.csv. Never dropped silently."""
    rows = [dc for dc in result.discount_checks if dc.warnings]
    if not rows:
        return 0
    rdir = Path(records_dir)
    path = rdir / "discount_warnings.csv"
    try:
        rdir.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=DISCOUNT_CSV_COLUMNS)
            if new:
                w.writeheader()
            for dc in rows:
                w.writerow({
                    "run_time": run_time, "quote_number": result.quote_number,
                    "quote_version": result.version, "line": dc.line, "sku": dc.sku,
                    "discount_pct": dc.discount_pct, "expected_net": dc.expected_net,
                    "stated_net": dc.stated_net, "difference": dc.difference,
                    "discount_approved_by": dc.discount_approved_by or "",
                    "cpq_approval_ref": dc.cpq_approval_ref or "",
                    "warnings": ";".join(dc.warnings), "rules_version": result.rules_version,
                })
    except OSError as exc:
        raise OSError(f"records directory not writable ({path}): {exc}; discount warnings not recorded") from exc
    return len(rows)


def review_case(case: Case, rules: Rules) -> QuoteReviewResult:
    if case.rules_version is not None and str(case.rules_version) != rules.version:
        raise RulesError(f"{case.case_id} was written for rules {case.rules_version}, rules file is {rules.version}")
    return review_quote(case.quote, case.account, rules)


def batch_row(case_id: str, r: QuoteReviewResult) -> dict:
    return {
        "case_id": case_id, "quote_number": r.quote_number, "version": r.version,
        "rules_version": r.rules_version, "valid": str(r.valid).lower(),
        "blocking_rules": ";".join(sorted({b.rule for b in r.blocking})),
        "warnings": format_warnings(r), "approvers": format_approvers(r),
        "segment": r.segment or "", "booked_arr": r.booked_arr or "", "acv": r.acv or "",
        "tcv": r.tcv or "", "concession_value": r.concession_value or "",
        "arr_schedule": ";".join(r.arr_schedule or []),
        "discount_warning_lines": ";".join(str(dc.line) for dc in r.discount_checks if dc.warnings),
    }


def run_batch(dirs: list[str | Path], rules: Rules, csv_path: str | Path, records_dir: str | Path,
              run_time: str | None = None) -> list[dict]:
    run_time = run_time or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    rows = []
    for path in discover_cases(dirs):
        case = load_case(path)
        result = review_case(case, rules)
        append_discount_warnings(result, records_dir, run_time)
        rows.append(batch_row(case.case_id, result))
    with Path(csv_path).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=BATCH_CSV_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return rows


# ---- command line -------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dealdesk.review", description="DD-004 quote review")
    ap.add_argument("quote", nargs="?", help="quote.json, a deal folder, or a quote-only case file")
    ap.add_argument("--rules", required=True, help="rules file, e.g. rules/deal_desk_rules_v1.4.json")
    ap.add_argument("--expect-version", help="stop unless the rules file is this version")
    ap.add_argument("--batch", nargs="+", metavar="DIR", help="review every case in these folders")
    ap.add_argument("--csv", help="batch output CSV (one row per quote)")
    ap.add_argument("--records", default="records", help="folder for discount_warnings.csv (default: records)")
    args = ap.parse_args(argv)

    try:
        rules = load_rules(args.rules, args.expect_version)
        if args.batch:
            if not args.csv:
                ap.error("--batch needs --csv")
            rows = run_batch(args.batch, rules, args.csv, args.records)
            print(f"{len(rows)} quotes reviewed with rules {rules.version}; wrote {args.csv}")
            return 0
        if not args.quote:
            ap.error("give a quote file or --batch")
        case = load_case(args.quote)
        result = review_case(case, rules)
        append_discount_warnings(result, args.records, dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        print(json.dumps(result.to_json_dict(), indent=2, ensure_ascii=False))
        return 0
    except (RulesError, InputError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
