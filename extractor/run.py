"""DD-007 runner: LLM extraction for the clauses DD-014 queued, merged into the extraction.

    python -m extractor.run --all                          # replay recorded fixtures (offline, free)
    python -m extractor.run --all --check                  # fail if a committed output is stale
    python -m extractor.run tests/deals/DL-10 --live --record             # Mistral, records run 1
    python -m extractor.run --all --uv --live --record --runs 3           # comparison runs 1-3
    python -m extractor.run --all --uv --provider ollama --live --record --runs 3

Replay (the default) needs no key and no network. `--live` is the only way to call a
model. Live Mistral calls need MISTRAL_API_KEY and the two price variables in .env; the
spend guard stops the run before the running total reaches LLM_BUDGET_EUR (4 EUR).
`--uv` adds UV-01, the unreadable-value case (extractor/cases.py).

Writes, next to precheck_extraction.json, for the default provider only (DEC-35):
- llm_report.json  per queued clause: fields with verified snippets, repairs, tokens,
                   cost, latency; flags (C-19, C-21); pipeline status
- extraction.json  contract_extraction/v1.2: the pre-check extraction with the LLM
                   values filling only fields the pre-check left empty
Live runs log redacted requests and answers to logs/llm/ (git-ignored, deleted after
30 days) and every call's cost to logs/llm/spend.jsonl.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from dealdesk.contracts.library import load_json
from dealdesk.precheck.run import DEALS_DIR, Precheck

from .base import PROMPT_VERSION, ExtractionResult, Ledger, Provider, extract, purge_old_logs
from .cases import unreadable_value_case
from .clauses import Catalog, tasks_from
from .config import REPO, ConfigError, Settings
from .replay import FixtureError, RecordingProvider, ReplayProvider, fixture_path

DEFAULT_PROVIDER = "mistral"
LOG_DIR = REPO / "logs" / "llm"
SPEND_LEDGER = LOG_DIR / "spend.jsonl"
OUT_REPORT = "llm_report.json"
OUT_EXTRACTION = "extraction.json"
REPORT_SCHEMA = "llm_report/v1"
RULES_VERSION = "1.4"


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=1, ensure_ascii=False) + "\n"


def live_provider(name: str, settings: Settings) -> Provider:
    if name == "mistral":
        from .mistral import MistralProvider
        return MistralProvider(settings)
    if name == "ollama":
        from .ollama import OllamaProvider
        return OllamaProvider(settings)
    raise ConfigError(f"unknown provider {name}")


# ---------------------------------------------------------------- merge


def merge(extraction: dict[str, Any], results: list[ExtractionResult]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Fill only empty fields (deterministic wins). A clash is a C-19 guard flag."""
    out = copy.deepcopy(extraction)
    flags: list[dict[str, Any]] = []
    filled: list[str] = []
    for r in results:
        if r.verified is None:
            continue
        for path, wrapper in r.verified.fields.items():
            group, name = path.split(".", 1)
            current = out[group][name]
            if current["status"] != "not_found":
                if wrapper["status"] != "not_found" and wrapper["value"] != current["value"]:
                    flags.append({"rule": "C-19", "type": "precheck_llm_conflict", "clause_id": r.clause_id,
                                  "field": path, "precheck": current["value"], "llm": wrapper["value"]})
                continue
            if wrapper["status"] != "not_found":
                out[group][name] = wrapper
                filled.append(path)
        for c in r.verified.other_clauses:
            out["legal"]["other_non_standard_clauses"].append(c)
        emb = r.verified.embedded_instructions
        if emb["value"] and not out["safety"]["embedded_instructions_detected"]:
            out["safety"] = {"embedded_instructions_detected": True, "snippet": emb["source_snippet"]}
    if results:
        r0 = results[0]
        out["notes"] = (f"{extraction.get('notes', '')} DD-007 ({r0.provider}, {r0.model}, {PROMPT_VERSION}): "
                        f"{len(results)} clause(s) read by the LLM; filled {', '.join(filled) or 'no field'}.").strip()
    return out, flags


def deal_report(case_id: str, provider: Provider, results: list[ExtractionResult],
                refused: list[dict[str, Any]], unsupported: list[dict[str, Any]],
                merge_flags: list[dict[str, Any]]) -> dict[str, Any]:
    flags = list(refused) + list(unsupported) + list(merge_flags)
    for r in results:
        if r.verified is not None:
            flags += r.verified.flags
    reasons = sorted({r.status for r in results if r.status != "ok"}
                     | {f["type"] for f in flags if f.get("rule") in ("C-19", "C-21")})
    total = Decimal("0")
    tin = tout = calls = 0
    for r in results:
        total += r.usage.cost_eur
        tin, tout, calls = tin + r.usage.input_tokens, tout + r.usage.output_tokens, calls + r.calls
    return {
        "schema_version": REPORT_SCHEMA, "deal_id": case_id, "provider": provider.name,
        "model": results[0].model if results else provider.model, "prompt_version": PROMPT_VERSION,
        "rules_version": RULES_VERSION,
        "status": "review" if reasons else "ok",
        "review_reasons": reasons,
        "note": "The LLM only fills fields. PASS / REVIEW / BLOCK is decided by DD-008; "
                "'review' here means the pipeline itself needs a person (DD-007 errors and C-19 / C-21 flags).",
        "clauses": [r.to_json() for r in results],
        "flags": flags,
        "totals": {"calls": calls, "input_tokens": tin, "output_tokens": tout,
                   "cost_eur": str(total.quantize(Decimal("0.0001")))},
    }


# ---------------------------------------------------------------- one case


def run_case(case_id: str, report: dict[str, Any], extraction: dict[str, Any], account: dict[str, Any], *,
             provider_name: str, live: bool, record: bool, run_no: int, ledger: Ledger, settings: Settings | None,
             catalog: Catalog, log_dir: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    tasks, refused = tasks_from(report, extraction, account, catalog)
    unsupported = [{"rule": "C-19", "type": "not_read_by_llm", "clause_id": t.clause_id, "slots": t.unsupported}
                   for t in tasks if t.unsupported]
    results: list[ExtractionResult] = []
    used: Provider | None = None
    for task in tasks:
        if live:
            assert settings is not None
            provider: Provider = RecordingProvider(live_provider(provider_name, settings))
        else:
            provider = ReplayProvider(fixture_path(provider_name, case_id, task.clause_id, run_no))
        used = provider
        logger = _logger(log_dir, provider_name, run_no) if live and log_dir is not None else None
        result = extract(task, provider, ledger, log=logger)
        results.append(result)
        if live and record and isinstance(provider, RecordingProvider) and result.status != "pipeline_error":
            provider.save(fixture_path(provider_name, case_id, task.clause_id, run_no), case_id, task.clause_id, run_no)
    merged, merge_flags = merge(extraction, results)
    holder = used or _NoCall(provider_name)
    return deal_report(case_id, holder, results, refused, unsupported, merge_flags), merged


class _NoCall(Provider):
    def __init__(self, name: str) -> None:
        self.name = name
        self.model = "none (no clause queued)"


def _logger(log_dir: Path, provider: str, run_no: int):
    def log(entry: dict[str, Any]) -> None:
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        name = f"{stamp}_{entry['deal_id']}_{entry['clause_id']}_{provider}_r{run_no}_{entry['round']}.json"
        (log_dir / name).write_text(dumps(entry), encoding="utf-8")
    return log


# ---------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m extractor.run", description=__doc__.split("\n")[0])
    ap.add_argument("deal_dirs", nargs="*", type=Path)
    ap.add_argument("--all", action="store_true", help="every deal under tests/deals")
    ap.add_argument("--uv", action="store_true", help="add UV-01, the unreadable-value case")
    ap.add_argument("--provider", choices=["mistral", "ollama"], default=DEFAULT_PROVIDER)
    ap.add_argument("--live", action="store_true", help="call the model (otherwise replay fixtures)")
    ap.add_argument("--record", action="store_true", help="with --live: save the answers as fixtures")
    ap.add_argument("--runs", type=int, default=1, help="runs per clause (3 for the comparison)")
    ap.add_argument("--check", action="store_true", help="replay only: fail if a committed output is stale")
    args = ap.parse_args(argv)
    if args.record and not args.live:
        ap.error("--record needs --live")
    if args.check and args.live:
        ap.error("--check replays fixtures; it can't be combined with --live")
    if not 1 <= args.runs <= 3:
        ap.error("--runs must be 1, 2 or 3")
    dirs = sorted(p.parent for p in DEALS_DIR.glob("*/precheck_report.json")) if args.all else args.deal_dirs
    if not dirs and not args.uv:
        ap.error("name a deal folder, or use --all and/or --uv")

    settings = None
    log_dir = None
    if args.live:
        try:
            settings = Settings.load()
            budget = settings.budget_eur
            live_provider(args.provider, settings)   # fail fast on a missing setting
        except ConfigError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        purge_old_logs(LOG_DIR)
        ledger = Ledger(SPEND_LEDGER, budget)
        log_dir = LOG_DIR
        print(f"Live run: {args.provider}. Spent so far {ledger.total:.4f} EUR of the {budget} EUR limit.")
    else:
        ledger = Ledger(None, Decimal("4"))

    catalog = Catalog()
    cases: list[tuple[str, dict, dict, dict, Path | None]] = []
    for d in dirs:
        cases.append((d.name, load_json(d / "precheck_report.json"), load_json(d / "precheck_extraction.json"),
                      load_json(d / "account.json"), d))
    if args.uv:
        uv_id, rep, ext, acc, _ = unreadable_value_case(Precheck())
        cases.append((uv_id, rep, ext, acc, None))

    write = not args.live and args.provider == DEFAULT_PROVIDER
    stale, failed = [], False
    pending: list[tuple[Path, str]] = []
    for run_no in range(1, args.runs + 1):
        for case_id, rep, ext, acc, d in cases:
            try:
                report, merged = run_case(case_id, rep, ext, acc, provider_name=args.provider, live=args.live,
                                          record=args.record, run_no=run_no, ledger=ledger, settings=settings,
                                          catalog=catalog, log_dir=log_dir)
            except FixtureError as exc:
                print(f"ERROR {case_id}: {exc}. Record it with: python -m extractor.run "
                      f"{'--uv' if d is None else d.relative_to(REPO)} --provider {args.provider} --live --record",
                      file=sys.stderr)
                failed = True
                continue
            t = report["totals"]
            print(f"{case_id} run {run_no}: {len(report['clauses'])} clause(s), {t['calls']} call(s), "
                  f"{t['input_tokens']}+{t['output_tokens']} tokens, {t['cost_eur']} EUR | "
                  f"{report['status']} {report['review_reasons'] or ''}")
            for c in report["clauses"]:
                for err in c["errors"]:      # provider / guard / validation messages; never a key or header
                    print(f"    {c['clause_id']}: {err}", file=sys.stderr)
            if write and run_no == 1 and d is not None:
                for name, obj in ((OUT_REPORT, report), (OUT_EXTRACTION, merged)):
                    f, fresh = d / name, dumps(obj)
                    if args.check:
                        if not f.exists() or f.read_text(encoding="utf-8") != fresh:
                            stale.append(str(f.relative_to(REPO)))
                    else:
                        pending.append((f, fresh))
    if failed and pending:
        print("Nothing written: every queued clause needs a recorded fixture first.", file=sys.stderr)
    elif pending:
        for f, fresh in pending:
            f.write_text(fresh, encoding="utf-8")
    if args.live:
        print(f"Project LLM spend so far: {ledger.total:.4f} EUR (limit {ledger.budget} EUR, cap 5 EUR).")
    if stale:
        print("stale (run without --check):\n  " + "\n  ".join(stale), file=sys.stderr)
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
