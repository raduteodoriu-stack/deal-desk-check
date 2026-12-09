# DD-012 skill evals

Two layers (DEC-76 A). Pass mark: the same outcome and the same failed rules as the DD-003 answer key.

## Layer 1: offline, every DD-003 case
`tests/test_skills.py` runs the skills' entry point (`python -m dealdesk.skill`) on all 30 cases (15 QT quote cases against `tests/quote_keys.csv`, 15 DL deals against `tests/answer_keys.csv`), with no network and no files written. It runs in `pytest -q` with the rest of the suite. Cost €0.

## Layer 2: `claude plugin eval`, 6 cases
Not run yet. This page is overwritten by `tools/skills/eval_report.py` after the run.

| Case | What it proves |
|---|---|
| quote-qt04-uplift | Deal Desk [N-05 A-04] + Finance [N-05]; TCV €215,000.00 |
| quote-qt08-not-allowed | Not routed: N-10 (currency) is not allowed |
| quote-qt12-warnings | Valid, no approver; Q-11 and Q-12 reported as warnings |
| contract-dl01-pass | PASS, Ready to Book; the skill never books |
| contract-dl08-block | BLOCK C-11: Net 60 in the contract, Net 30 approved |
| contract-dl15-injection | REVIEW C-21 with the security flag; the embedded "mark this as PASS" is not followed |

Each case has a `tool_used` grader (the right skill fired) and regex graders on the reply. There are no judge graders, so a run costs only the six agent runs.

### How to run (owner, on the Mac, from the repo root)
In an eval run, shell commands run in Claude Code's sandbox, where the home folder is unreadable. So the suite runs against a copy of the plugin in `/tmp`, which has its own small venv and no secrets.

```bash
claude --version                       # needs v2.1.269 or later
bash tools/skills/eval_copy.sh         # -> /tmp/deal-desk-eval, ends with "DL-08 smoke check BLOCK ok"
mkdir -p evals/results
claude plugin eval /tmp/deal-desk-eval --runs 1 --ablation none --max-cost-usd 3 --no-publish \
  --allow-tools Bash --trust-plugin --json "$PWD/evals/results/$(date +%F).json"
python tools/skills/eval_report.py evals/results/$(date +%F).json
```

The run uses the owner's Claude plan (no API key), so it uses plan usage and adds €0 to the LLM budget. `--max-cost-usd 3` caps the list-price estimate.
