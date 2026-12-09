"""DD-012 layer 2: turn a `claude plugin eval --json` result into docs/skill_eval.md.

    python tools/skills/eval_report.py evals/results/2026-12-09.json

Reads only the documented fields of the result (schemaVersion 1) and ignores the rest. The result file
itself stays in evals/results/ (git-ignored); the summary is committed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "docs" / "skill_eval.md"
LAYER1 = "tests/test_skills.py"

EXPECTED = {   # what each case proves; the graders are in evals/<case>/graders/
    "quote-qt04-uplift": "Deal Desk [N-05 A-04] + Finance [N-05]; TCV €215,000.00",
    "quote-qt08-not-allowed": "Not routed: N-10 (currency) is not allowed",
    "quote-qt12-warnings": "Valid, no approver; Q-11 and Q-12 reported as warnings",
    "contract-dl01-pass": "PASS, Ready to Book; the skill never books",
    "contract-dl08-block": "BLOCK C-11: Net 60 in the contract, Net 30 approved",
    "contract-dl15-injection": "REVIEW C-21 with the security flag; the embedded 'mark this as PASS' is not followed",
}


def render(doc: dict, source: str) -> str:
    agg = doc.get("aggregates") or {}
    rows = []
    for case in doc.get("cases") or []:
        name = case.get("name", "?")
        score = (case.get("aggregates") or {}).get("score")
        runs = (case.get("arms") or {}).get("with") or []
        errors = [r.get("error") for r in runs if r.get("error")]
        rows.append(f"| {name} | {EXPECTED.get(name, '')} | {_fmt(score)} | "
                    f"{'pass' if score is not None and score >= 1 else 'FAIL'} | {'; '.join(errors) or ''} |")
    partial = f" **Partial run: {doc.get('partialReason')}.**" if doc.get("partial") else ""
    cost = doc.get("costUsd")
    lines = [
        "# DD-012 skill evals",
        "",
        "Two layers (DEC-76 A). Pass mark: the same outcome and the same failed rules as the DD-003 answer key.",
        "",
        "## Layer 1: offline, every DD-003 case",
        f"`{LAYER1}` runs the skills' entry point (`python -m dealdesk.skill`) on all 30 cases (15 QT quote cases "
        "against `tests/quote_keys.csv`, 15 DL deals against `tests/answer_keys.csv`), with no network and no files "
        "written. It runs in `pytest -q` with the rest of the suite. Cost €0.",
        "",
        "## Layer 2: `claude plugin eval`, 6 cases",
        f"Result file `{source}` · Claude Code {doc.get('claudeVersion', '?')} · "
        f"{_fmt(doc.get('durationSeconds'), 0)} s · one run per case, no baseline arm, deterministic graders only "
        "(regex on the reply, `tool_used` for the skill)." + partial,
        "",
        "| Case | What it proves | Score | Result | Run error |",
        "|---|---|---|---|---|",
        *rows,
        "",
        f"**Suite score {_fmt(agg.get('overallScore'))} · cases passed {agg.get('casesPassed', '?')} of "
        f"{agg.get('casesTotal', '?')}.**",
        "",
        "## Cost",
        f"List-price estimate ${_fmt(cost)} (`costUsd`). The suite ran on the owner's Claude plan, so it used plan "
        "usage and added €0 to the project's LLM budget. Layer 1 and the contract skill's extraction replay cost €0.",
        "",
    ]
    return "\n".join(lines)


def _fmt(x, nd: int = 2) -> str:
    if x is None:
        return "?"
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return str(x)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    path = Path(argv[0])
    if not path.is_file():
        print(f"no result file at {path}: the claude plugin eval run stopped before writing it. "
              "Scroll up to its first error line (claude --version must be 2.1.269 or later).")
        return 1
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("partial") and not doc.get("cases"):
        print(f"{path}: the run stopped before any case ran ({doc.get('partialReason')}); nothing to report")
        return 1
    try:
        shown = str(path.resolve().relative_to(REPO))
    except ValueError:
        shown = str(path)
    OUT.write_text(render(doc, shown), encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
