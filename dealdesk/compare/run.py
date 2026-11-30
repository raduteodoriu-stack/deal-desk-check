"""DD-008 runner: compare contracts with Quote, Opportunity and Account; decide PASS / REVIEW / BLOCK.

    python -m dealdesk.compare tests/deals/DL-08          # one deal: prints findings, writes its result
    python -m dealdesk.compare --all                      # every deal + UV-01, the CSVs and docs/test_report.md
    python -m dealdesk.compare --all --check              # fail if a committed result or the report is stale
    python -m dealdesk.compare tests/deals/DL-10 --provider ollama   # same deal with the comparison model's
                                                          # recorded answers (in memory, nothing written)

Offline: the LLM values come from the committed DD-007 outputs (extraction.json,
llm_report.json) or, with --provider ollama and for UV-01, from replaying the recorded
fixtures. No network call is ever made here.

Writes (default provider only):
- tests/deals/<deal>/contract_check_result.json   contract_check_result/v1 (no timestamp)
- out/contract_checks.csv, out/contract_check_findings.csv   for the DD-005 bulk upsert
  (git-ignored; Run_At__c is the time of the run)
- docs/test_report.md (--all)
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from dealdesk.rules import load_rules

from .decide import evaluate
from .export_sf import write_csvs
from .load import _read, build, load_deal
from .score import ANSWER_KEYS, EXTRA_KEYS, load_keys, render, rule_set, score

REPO = Path(__file__).resolve().parents[2]
DEALS = REPO / "tests" / "deals"
RULES = REPO / "rules" / "deal_desk_rules_v1.4.json"
REPORT = REPO / "docs" / "test_report.md"
OUT = REPO / "out"
RESULT_FILE = "contract_check_result.json"
DEFAULT_PROVIDER = "mistral"


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=1, ensure_ascii=False) + "\n"


def replayed(case_id: str, report: dict, extraction: dict, account: dict, provider: str) -> tuple[dict, dict]:
    """(llm_report, merged extraction) from the recorded fixtures, in memory (DD-007 replay)."""
    from extractor.base import Ledger
    from extractor.clauses import Catalog
    from extractor.run import run_case
    return run_case(case_id, report, extraction, account, provider_name=provider, live=False, record=False,
                    run_no=1, ledger=Ledger(None, Decimal("4")), settings=None, catalog=Catalog())


def run_deal(deal_dir: Path, rules, provider: str, run_id: str) -> dict[str, Any]:
    if provider == DEFAULT_PROVIDER:
        return evaluate(load_deal(deal_dir, rules), run_id)
    pre = _read(deal_dir / "precheck_report.json")
    acc = _read(deal_dir / "account.json")
    llm, ext = replayed(deal_dir.name, pre, _read(deal_dir / "precheck_extraction.json"), acc, provider)
    return evaluate(build(deal_dir.name, rules, _read(deal_dir / "quote.json"), _read(deal_dir / "opportunity.json"),
                          acc, ext, pre, llm), run_id)


def run_uv(rules, provider: str, run_id: str) -> dict[str, Any]:
    """UV-01 (DEC-32): DL-03 with 'forty-five (45) days'; quote, Opportunity and Account are DL-03's."""
    from extractor.cases import UV_SOURCE, unreadable_value_case
    case_id, pre, ext, acc, _ = unreadable_value_case()
    llm, merged = replayed(case_id, pre, ext, acc, provider)
    src = DEALS / UV_SOURCE
    return evaluate(build(case_id, rules, _read(src / "quote.json"), _read(src / "opportunity.json"), acc, merged,
                          pre, llm), run_id)


def print_result(r: dict[str, Any]) -> None:
    flag = " SECURITY FLAG" if r["security_flag"] else ""
    print(f"{r['deal_id']}: {r['outcome']} {r['failed_rules'] or ''}{flag} "
          f"({r['summary']['passed']} passed, {r['summary']['not_evaluable']} not evaluable, "
          f"{r['summary']['llm_calls']} LLM call(s))")
    for f in r["findings"]:
        tail = f" [follows {f['follows_from']}]" if f.get("follows_from") else ""
        print(f"    {f['rule']} {f['severity']:6} {f['item']}: expected {f['expected']!r}, found {f['found']!r}{tail}")
    for n in r["reviewer_notes"]:
        print(f"    note: {n}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dealdesk.compare", description=__doc__.split("\n")[0])
    ap.add_argument("deal_dirs", nargs="*", type=Path)
    ap.add_argument("--all", action="store_true", help="every deal under tests/deals, UV-01 and the scorer")
    ap.add_argument("--provider", choices=["mistral", "ollama"], default=DEFAULT_PROVIDER)
    ap.add_argument("--rules", type=Path, default=RULES)
    ap.add_argument("--run-id", default="R001")
    ap.add_argument("--run-at", default=None, help="Run_At__c for the CSVs (default: now, UTC)")
    ap.add_argument("--out", type=Path, default=OUT, help="folder for the two CSVs")
    ap.add_argument("--check", action="store_true", help="write nothing; fail if a committed output is stale")
    args = ap.parse_args(argv)
    dirs = sorted(DEALS.glob("DL-*")) if args.all else [Path(d) for d in args.deal_dirs]
    if not dirs:
        ap.error("name a deal folder or use --all")
    rules = load_rules(args.rules)
    write = args.provider == DEFAULT_PROVIDER and not args.check
    results: dict[str, dict[str, Any]] = {}
    stale: list[str] = []
    for d in dirs:
        r = run_deal(d, rules, args.provider, args.run_id)
        results[r["deal_id"]] = r
        print_result(r)
        target = d / RESULT_FILE
        if args.check and args.provider == DEFAULT_PROVIDER:
            if not target.exists() or target.read_text(encoding="utf-8") != dumps(r):
                stale.append(str(target))
        elif write:
            target.write_text(dumps(r), encoding="utf-8")
    extra: dict[str, dict[str, Any]] = {}
    if args.all:
        extra["UV-01"] = run_uv(rules, args.provider, args.run_id)
        print_result(extra["UV-01"])
    if write:
        run_at = args.run_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        checks, finds = write_csvs(list(results.values()), args.out, run_at)
        print(f"wrote {checks} and {finds}")
    if args.all and args.provider == DEFAULT_PROVIDER:
        keys = load_keys(REPO / ANSWER_KEYS)
        all_rules = [r["id"] for r in rules.raw["contract_checks"]["rules"]]
        planted = set().union(*(rule_set(k["expected_failed_rules"]) for k in keys.values()))
        unit_only = [r for r in all_rules if r not in planted]
        s = score(results, keys, all_rules)
        xs = score(extra, load_keys(REPO / EXTRA_KEYS), all_rules)
        llm0 = next(iter(results.values()))
        meta = {"rules_version": rules.version, "run_id": args.run_id, "provider": args.provider,
                "prompt_version": next((r["prompt_version"] for r in results.values() if r["summary"]["llm_calls"]),
                                       llm0["prompt_version"])}
        text = render(s, xs, meta, unit_only)
        if args.check:
            if not REPORT.exists() or REPORT.read_text(encoding="utf-8") != text:
                stale.append(str(REPORT))
        else:
            REPORT.write_text(text, encoding="utf-8")
            print(f"wrote {REPORT}")
        print(f"K-09 {s.k09}  K-10 {s.k10}  K-11 {s.k11}  outcomes {s.outcome_matches}/{len(s.rows)}")
    if stale:
        print("stale (run without --check):\n  " + "\n  ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
