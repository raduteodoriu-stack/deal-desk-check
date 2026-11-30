# Deal Desk & Contract-to-Booking Check

> Portfolio project · synthetic data only · fictional company **MoP Cloud** (research-technology SaaS, ES/PT/FR) · pricing structure modelled on Seqera's public model (platform plans + committed compute credits)

## The problem
As deals get more complex (multi-year terms, step-ups, committed credits, non-standard terms), three things break:
1. Quotes go out with discounts and terms nobody approved.
2. Approvals stall because nobody knows who has to approve what.
3. Bookings don't match the signed contract, and Finance finds out at month-end close or at renewal.

## What this does
- **Quote review:** checks every quote against one versioned policy (price book, discount bands, non-standard terms), computes ARR / ACV / TCV, and works out the approval path. Salesforce routes the approvals.
- **Contract-to-booking check:** before a Closed Won deal is booked, the signed contract is compared with a standard template and playbook (hash, diff, regex). An LLM reads only the clauses that changed, and must quote its source. Deterministic code then runs 23 checks against the Opportunity, Quote and Account and returns **PASS / REVIEW / BLOCK**. A Salesforce validation rule blocks booking until the check passes or a named person clears it with a reason.

## Status
| Card | Title | Phase | Status |
|---|---|---|---|
| DD-001 | Scope & governance | MVP | Done |
| DD-002 | Policy & rules v1.4 | MVP | Done |
| DD-003 | Test deal set & answer keys | MVP | Done |
| DD-004 | Quote engine (slim) | MVP | Done |
| DD-006 | Standard contract, clause playbook, generator | MVP | Done |
| DD-014 | Deterministic pre-check: hash, diff, regex | MVP | Done |
| DD-007 | LLM extraction for changed clauses | MVP | Done |
| DD-008 | Comparator & decision | MVP | Done |
| DD-005 | Salesforce thin slice: gate, approvals, Flows | MVP | In progress (source and runbooks built; org steps next) |
| DD-013 | Portfolio (slim) | MVP | Not started |
| DD-012 | Claude skills | Post-MVP | Deferred |
| DD-009 | n8n orchestration | Post-MVP | Deferred |
| DD-010 | Booking queue & Finance export | Post-MVP | Deferred |
| DD-011 | Analytics (dbt + Superset) | Post-MVP | Deferred |

Progress is tracked as one GitHub issue per card on the project board. Card details: `docs/cards/04_roadmap_cards.md`.

## Repo layout
```
rules/       versioned policy (deal_desk_rules_vX.Y.json): the single source of truth
schemas/     contract_extraction_v1.2.json (extraction output contract)
docs/cards/  DD-xxx cards (scope, policy, roadmap, test method, architecture)
contracts/   standard template + clause playbook (DD-006)
dealdesk/    engine: quote engine, pre-check, comparator (DD-004, DD-014, DD-008)
extractor/   LLM extraction, provider-agnostic (DD-007)
prompts/     versioned prompts
tests/       deals, answer keys + pytest
salesforce/  Salesforce metadata (SF CLI project, DD-005)
tools/github/ issue bodies + setup script for the GitHub Project
n8n/, reporting/, skills/   post-MVP (DD-009, DD-011, DD-012)
```

## Run the tests
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q
```

## Review a quote (DD-004)
```bash
# one quote: prints quote_review_result/v1 (ARR schedule, ACV, TCV, approvers, warnings)
python -m dealdesk.review tests/deals/DL-01 --rules rules/deal_desk_rules_v1.4.json
# every test case: one CSV row per quote (used by the DD-005 Flow parity check)
python -m dealdesk.review --batch tests/deals tests/quotes --rules rules/deal_desk_rules_v1.4.json --csv out.csv
```
Q-11 / Q-12 discount warnings are also appended to `records/discount_warnings.csv` (git-ignored).

## Generate the test contracts (DD-006)
```bash
# one deal: writes tests/deals/DL-10/contract.txt and contract_manifest.json
python -m dealdesk.contracts.generate tests/deals/DL-10
# every deal, or check that the committed contracts are current
python -m dealdesk.contracts.generate --all
python -m dealdesk.contracts.generate --check --all
# rebuild the readable playbook from contracts/playbook_v1.json
python -m dealdesk.contracts.render_playbook
```
The standard template is `contracts/template/standard_v1.txt` (18 clauses, one clause ID per heading); `standard_v1.json` holds page layout, slot formats and masked hashes; `contracts/playbook_v1.json` holds allowed variants and forbidden examples. Every contract starts with `FICTIONAL SAMPLE`.

## Pre-check a contract (DD-014)
```bash
# one deal: writes precheck_extraction.json (contract_extraction/v1.2) and precheck_report.json
python -m dealdesk.precheck tests/deals/DL-10
# every deal, or check that the committed outputs are current
python -m dealdesk.precheck --all
python -m dealdesk.precheck --check --all
```
No LLM and no network. Each clause is matched against the standard wording and the playbook's allowed variants (typed slot patterns built from `standard_v1.json` and `playbook_v1.json`), fingerprinted with the masked SHA-256, and its values read with their source line. Only changed or unrecognised clauses, or a value that can't be read, go to `llm_queue` for DD-007. Missing pages (C-20), missing required clauses and text aimed at an AI (C-21) are flagged; a flagged clause is never queued. Field meanings and injection phrases are in `contracts/precheck_v1.json`. On the test set: 238 clauses read, 3 queued, 0 calls for the 3 clean deals.

## Extract changed clauses with an LLM (DD-007)
```bash
# offline: replay the recorded model answers (no key, no network, 0 EUR)
python -m extractor.run --all
python -m extractor.run --all --check
python -m extractor.compare          # writes reports/model_comparison.md from the fixtures
# live (owner only): Mistral free Experiment plan by default, Ollama locally for the comparison
python -m extractor.run --all --uv --live --record --runs 3      # prompt extract_v2 (DEC-40)
python -m extractor.run --all --uv --provider ollama --live --record --runs 3
```
Only the clauses DD-014 queued are sent, one call each, with known names and emails redacted. Every value must come with a snippet found word for word in the clause, or it is dropped and C-19 is raised. The LLM never decides PASS / REVIEW / BLOCK. Settings are in `.env` (see `.env.example`); a spend guard stops live calls at 4 EUR, under the 5 EUR project cap. Data handling: Mistral's API needed the minimum paid credits in practice (DEC-39); the whole recorded test set cost 0.0174 EUR, 0.0347 EUR with the earlier prompt. Mistral may use requests for training on its free plan, which is acceptable here only because every contract is synthetic; the Ollama model runs on the local machine. Results: `reports/model_comparison.md` (Mistral 100% of fields, llama3.1:8b 78%: it missed the credits on DL-10).

## Check a contract before booking (DD-008)
```bash
python -m dealdesk.compare tests/deals/DL-08          # one deal: outcome and every finding
python -m dealdesk.compare --all                      # 15 deals + UV-01, CSVs for Salesforce, docs/test_report.md
python -m dealdesk.compare --all --check              # fail if a committed result or the report is stale
python -m dealdesk.compare tests/deals/DL-10 --provider ollama   # same deal with the comparison model's answers
```
Plain code applies C-01 to C-23 to the contract values from DD-014 and DD-007 and returns PASS / REVIEW / BLOCK, with expected, found, page and the contract text for every finding. Expected terms are the approved quote terms where an approval is recorded, otherwise the standard. Nothing books automatically: BLOCK and REVIEW need a named Deal Desk user and a reason code in Salesforce. `out/contract_checks.csv` and `out/contract_check_findings.csv` load into DD-005 with `sf data upsert bulk`. Results on the test set: `docs/test_report.md` (K-09 catch rate 100%, K-10 false block rate 0%, K-11 finding precision 100%).

## Principles
Rules before code · hand-written answer keys before code · deterministic checks before AI · the LLM extracts, code decides · a human books · synthetic data only · no secrets in git.

## Licence
MIT
