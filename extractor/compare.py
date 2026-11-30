"""DD-007 model comparison (DEC-21 decision 5, comparison model per DEC-31).

    python -m extractor.compare            # reads recorded fixtures only: offline, free

For every case in tests/llm_expected.json and every provider, replays runs 1-3 from
the fixtures through the same verification as production, then scores:
- accuracy       correct fields / fields asked, over all runs (value right AND snippet verified)
- snippet pass   verified snippets / snippets the model gave
- stability      runs whose field statuses and values equal run 1 (snippets may differ)
- cost, tokens   from the recorded usage (Ollama runs locally: 0 EUR)
- latency        mean per clause, including repair calls
Writes reports/model_comparison.md. A missing run is shown as missing, never guessed.
"""
from __future__ import annotations

import json
import statistics
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from dealdesk.contracts.library import load_json
from dealdesk.precheck.run import DEALS_DIR, Precheck

from .base import PROMPT_VERSION, ExtractionResult, Ledger, extract
from .cases import unreadable_value_case
from .clauses import Catalog, ClauseTask, tasks_from
from .config import REPO
from .replay import FixtureError, ReplayProvider, fixture_path
from .run import SPEND_LEDGER

EXPECTED = REPO / "tests" / "llm_expected.json"
REPORT = REPO / "reports" / "model_comparison.md"
PROVIDERS = ["mistral", "ollama"]
RUNS = 3


def load_expected(path: Path = EXPECTED) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def field_correct(expect: dict[str, Any], got: dict[str, Any]) -> bool:
    if got["status"] != expect["status"]:
        return False
    if "must_include" in expect:
        if not isinstance(got["value"], list):
            return False
        have = set(got["value"])
        return set(expect["must_include"]) <= have <= set(expect["must_include"]) | set(expect.get("may_include", []))
    want, value = expect.get("value"), got["value"]
    if isinstance(want, bool) or isinstance(value, bool):
        return want is value
    if isinstance(want, (int, float)) and isinstance(value, (int, float)):
        return Decimal(str(want)) == Decimal(str(value))
    return want == value


@dataclass
class Score:
    runs: list[ExtractionResult | None] = field(default_factory=list)
    correct: int = 0
    asked: int = 0
    snippets_given: int = 0
    snippets_ok: int = 0

    @property
    def done(self) -> list[ExtractionResult]:
        return [r for r in self.runs if r is not None]


def tasks_by_case(catalog: Catalog) -> dict[str, ClauseTask]:
    out: dict[str, ClauseTask] = {}
    for d in sorted(p.parent for p in DEALS_DIR.glob("*/precheck_report.json")):
        tasks, _ = tasks_from(load_json(d / "precheck_report.json"), load_json(d / "precheck_extraction.json"),
                              load_json(d / "account.json"), catalog)
        for t in tasks:
            out[f"{d.name}/{t.clause_id}"] = t
    uv_id, rep, ext, acc, _ = unreadable_value_case(Precheck())
    for t in tasks_from(rep, ext, acc, catalog)[0]:
        out[f"{uv_id}/{t.clause_id}"] = t
    return out


def score_case(task: ClauseTask, case_id: str, provider: str, expected: dict[str, Any],
               fixtures_root: Path | None = None) -> Score:
    s = Score()
    for run in range(1, RUNS + 1):
        kw = {} if fixtures_root is None else {"root": fixtures_root}
        path = fixture_path(provider, case_id, task.clause_id, run, **kw)
        try:
            result = extract(task, ReplayProvider(path), Ledger(None, Decimal("4")), sleep=lambda _: None)
        except FixtureError:
            s.runs.append(None)
            continue
        s.runs.append(result)
        got = result.verified.model_fields if result.verified else {}
        claimed = {f["field"] for f in (result.verified.flags if result.verified else [])
                   if f["type"] == "snippet_not_verified"}
        for name, want in expected["fields"].items():
            s.asked += 1
            w = got.get(name)
            if w is not None and field_correct(want, w):
                s.correct += 1
            if w is not None and w["status"] != "not_found":
                s.snippets_given += 1
                s.snippets_ok += 1
        s.snippets_given += len(claimed)
    return s


def _values(r: ExtractionResult) -> str:
    """Status and value per field. Snippets are left out: "no more than 6%" and "by no more than 6%"
    are both verified quotes of the same answer, so they don't make a run unstable."""
    fields = r.verified.model_fields if r.verified else {}
    return json.dumps({k: [w["status"], w["value"]] for k, w in fields.items()}, sort_keys=True)


def stable(score: Score) -> str:
    done = score.done
    if not done:
        return "-"
    first = _values(done[0])
    same = sum(1 for r in done if _values(r) == first)
    return f"{same}/{len(done)}"


def pct(a: int, b: int) -> str:
    return "-" if b == 0 else f"{a}/{b} ({100 * a / b:.0f}%)"


def build_report(fixtures_root: Path | None = None, ledger_path: Path = SPEND_LEDGER) -> str:
    expected = load_expected()
    tasks = tasks_by_case(Catalog())
    rows, totals = [], {p: {"correct": 0, "asked": 0, "sn_ok": 0, "sn": 0, "cost": Decimal("0"), "lat": [],
                            "tin": 0, "tout": 0, "runs": 0, "stable": 0, "cases": 0, "model": ""} for p in PROVIDERS}
    for key, exp in expected["cases"].items():
        case_id, clause_id = key.split("/")
        task = tasks.get(key)
        if task is None:
            rows.append(f"| {clause_id} ({case_id}) | - | not queued by DD-014 | | | | | |")
            continue
        for p in PROVIDERS:
            s = score_case(task, case_id, p, exp, fixtures_root)
            done = s.done
            t = totals[p]
            cost = sum((r.usage.cost_eur for r in done), Decimal("0"))
            lat = [r.latency_ms for r in done]
            tin = sum(r.usage.input_tokens for r in done)
            tout = sum(r.usage.output_tokens for r in done)
            reps = sum(r.repairs for r in done)
            if done:
                t["model"] = done[0].model
            t["correct"] += s.correct
            t["asked"] += s.asked
            t["sn_ok"] += s.snippets_ok
            t["sn"] += s.snippets_given
            t["cost"] += cost
            t["lat"] += lat
            t["tin"] += tin
            t["tout"] += tout
            t["runs"] += len(done)
            t["cases"] += 1
            st = stable(s)
            if st != "-" and st.split("/")[0] == st.split("/")[1] and len(done) == RUNS:
                t["stable"] += 1
            status = ", ".join(sorted({r.status for r in done})) or "not recorded"
            rows.append(f"| {clause_id} ({case_id}) | {p} | {len(done)}/{RUNS} | {pct(s.correct, s.asked)} | "
                        f"{pct(s.snippets_ok, s.snippets_given)} | {st} | {reps} | "
                        f"{tin}+{tout} | {cost:.4f} | {statistics.mean(lat):.0f} ms | {status} |" if lat else
                        f"| {clause_id} ({case_id}) | {p} | 0/{RUNS} | - | - | - | - | - | - | - | not recorded |")
    spend = Ledger(ledger_path if ledger_path.exists() else None, Decimal("4")).total
    lines = [
        "# Model comparison (DD-007)",
        "",
        f"Prompt `{PROMPT_VERSION}`, temperature 0, {RUNS} runs per clause, synthetic contracts only. "
        "Generated by `python -m extractor.compare` from the recorded fixtures in `tests/fixtures/llm/`; "
        "the expected values are hand-written in `tests/llm_expected.json`.",
        "",
        "Accuracy = fields with the right value and a verified snippet / fields asked, over all runs. "
        "Snippet pass = snippets found word for word in the clause / snippets given. "
        "Stability = runs whose field statuses and values equal run 1 (the quoted words may differ; each is still verified).",
        "",
        "| Clause (case) | Provider | Runs | Accuracy | Snippet pass | Stability | Repairs | Tokens in+out | Cost EUR | Mean latency | Status |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
        *rows,
        "",
        "## Totals",
        "",
        "| Provider | Model | Runs | Accuracy | Snippet pass | Stable clauses | Tokens in+out | Cost EUR | Mean latency |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for p in PROVIDERS:
        t = totals[p]
        lat = f"{statistics.mean(t['lat']):.0f} ms" if t["lat"] else "-"
        lines.append(f"| {p} | {t['model'] or '-'} | {t['runs']} | {pct(t['correct'], t['asked'])} | "
                     f"{pct(t['sn_ok'], t['sn'])} | {t['stable']}/{t['cases']} | {t['tin']}+{t['tout']} | "
                     f"{t['cost']:.4f} | {lat} |")
    lines += ["", "## Spend", "",
              f"- Recorded fixtures: {sum((totals[p]['cost'] for p in PROVIDERS), Decimal('0')):.4f} EUR.",
              f"- Project ledger `logs/llm/spend.jsonl` on the machine that ran this report: {spend:.4f} EUR "
              "(limit 4 EUR in code, cap 5 EUR).",
              "", "## Recommendation", "", recommend(totals), "",
              "## Earlier prompt", "",
              "Prompt `extract_v1` missed `renewal_uplift_cap_cycles` on DL-10 with both models (3 of 3 runs each). "
              "`extract_v2` adds a general rule for counting renewals to that field's help (DEC-40). The v1 results are "
              "kept in `reports/model_comparison_extract_v1.md`.", ""]
    return "\n".join(lines)


def recommend(totals: dict[str, dict[str, Any]]) -> str:
    m, o = totals["mistral"], totals["ollama"]
    if m["runs"] < m["cases"] * RUNS or o["runs"] < o["cases"] * RUNS:
        return "Not enough recorded runs yet to recommend a model (every clause needs 3 runs for both providers)."
    def acc(t: dict[str, Any]) -> float:
        return t["correct"] / t["asked"] if t["asked"] else 0.0
    if acc(m) >= acc(o):
        return (f"Keep Mistral ({m['model']}) as the default: accuracy {acc(m):.0%} vs {acc(o):.0%}, at "
                f"{m['cost']:.4f} EUR for the whole test set. The local model stays the fallback for data that must not leave the machine.")
    return (f"The local model ({o['model']}) scored higher ({acc(o):.0%} vs {acc(m):.0%}) at 0 EUR and keeps data on the "
            "machine; consider it as the default, after checking it on more clauses.")


def main(argv: list[str] | None = None) -> int:
    text = build_report()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
