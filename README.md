# Deal Desk & Contract-to-Booking Check

**Every quote checked against a versioned deal desk policy and routed to the right approvers. Every signed contract compared with what was sold before the deal is booked. Rules do the reading, an LLM reads only the clauses rules can't, and a named person clears every exception.**

[![tests](https://github.com/raduteodoriu-stack/deal-desk-check/actions/workflows/tests.yml/badge.svg)](https://github.com/raduteodoriu-stack/deal-desk-check/actions/workflows/tests.yml) ![answer keys](https://img.shields.io/badge/answer%20keys-15%2F15%20match-brightgreen) ![LLM spend](https://img.shields.io/badge/LLM%20spend-%E2%82%AC0.035-blue) ![data](https://img.shields.io/badge/data-synthetic%20only-lightgrey) ![licence](https://img.shields.io/badge/licence-MIT-lightgrey)

> Portfolio project · synthetic data only · fictional company **MoP Cloud** (research-technology SaaS selling in Spain, Portugal and France) · pricing structure modelled on Seqera's public model (platform plans plus committed compute credits)

## In 60 seconds
**The business problem.** As deals get bigger (multi-year terms, step-ups, committed credits, non-standard clauses), quotes go out with terms nobody approved, approvals stall, and bookings stop matching the signed contract. Finance finds out at month-end close, and the ARR reported to the board is wrong.

**What I built.** One versioned rules file drives two controls:
1. **Quote review:** price book, discount bands and 13 non-standard-term rules, with parallel approvals per role against business-day targets (Salesforce Flows + a Python engine that agree 15 of 15).
2. **Contract-to-booking check:** hash, template diff and regex read the standard text; an LLM (Mistral) reads only changed clauses and must quote them word for word; 23 deterministic checks return PASS / REVIEW / BLOCK; a Salesforce validation rule refuses booking until the check passes or a named Deal Desk user clears it with a reason.

**The outcome it is built for.** Fewer booking errors, faster quote turnaround, clean ARR, and a month-end close with Finance that needs no spreadsheet hunt.

| Result | Number | What it means |
|---|---|---|
| Planted contract errors caught (K-09: errors flagged with the right rule ÷ errors planted) | **100%** (12/12) | The gate stops wrong bookings |
| Clean deals wrongly blocked (K-10: clean deals given BLOCK ÷ clean deals) | **0%** (0/3) | Sales is not slowed by false alarms |
| Finding precision (K-11: correct findings ÷ all findings raised) | **100%** (17/17) | Every flag is worth a person's time |
| Clauses that needed the LLM | **3 of 238** | AI cost and risk stay tiny |
| LLM spend, whole project | **€0.035** (hard stop €4, cap €5) | Cheap to run at scale |
| December bookings reconciled (Salesforce = export = engine = dbt) | **€310,232 ARR / €851,144 TCV** | Month-end close with Finance to the cent |
| Salesforce routing vs the Python engine | **15/15** | Policy behaves the same everywhere |
| Automated tests (offline) · Salesforce manual tests · Claude skill evals | **788** · **62/62** · **6/6** | Every number above is reproducible |

ARR is the net recurring amount for a contract year at run-rate (one-offs and overage excluded); TCV is the recurring amount invoiced over the term plus net one-off amounts. Full definitions in [DD-002 §6](docs/cards/DD-002_deal_desk_policy_v1.md).

```mermaid
flowchart LR
  P[("Versioned policy<br/>rules JSON")] --> Q["Quote review<br/>ARR / ACV / TCV<br/>approvers per role"]
  Q --> S["Signed contract"]
  S --> D["Deterministic pre-check<br/>hash · diff · regex"]
  D -->|"3 of 238 clauses"| L["LLM extraction<br/>verbatim snippet required"]
  D --> C["23 checks<br/>PASS / REVIEW / BLOCK"]
  L --> C
  C --> G{"Booking gate<br/>in Salesforce"}
  G -->|"PASS, or cleared by a<br/>named person with a reason"| B["Finance books"]
  B --> R["Reconciled reporting<br/>dbt + Superset"]
```

![Salesforce Contract Check with a BLOCK result: each finding shows the expected value, the value found and the contract text](docs/sf_screenshots/04_contract_check_block.png)

**Where to look next:** [screenshots](#salesforce-slice-screenshots) · [test report](docs/test_report.md) · [December reconciliation](reports/booking_recon_2026-12.md) · [decision log (DEC-01 to DEC-83)](docs/cards/DD-001_scope.md) · [what this proves for a RevOps role](#what-this-proves)

## The problem
Deals get more complex as they grow: multi-year terms, step-ups, committed credits and non-standard terms. As that happens, three things break:
1. **Quotes go out with terms nobody approved.** A 75-day payment term or a 40% credit rollover reaches the customer before Finance or Legal has seen it.
2. **Approvals stall.** Nobody knows who has to approve what, so the quote waits in someone's inbox.
3. **Bookings don't match the signed contract.** A wrong year-3 amount, a missing uplift cap or an extra opt-out goes into the CRM as signed. Finance finds out at month-end close or at renewal, and the ARR reported to the board is wrong.

## What this does
Two jobs, both driven by one versioned policy file (`rules/deal_desk_rules_v1.x.json`):

- **Quote review.** Every quote is checked against the price book, the discount bands, the quote-validation rules and the non-standard-term rules. The review computes the contract values and works out who has to approve.
  - In Salesforce, a Flow shows the required approvers on every save.
  - Submitting the quote creates one approval per role, and the approvals run in parallel.
  - An Approve / Reject screen enforces the rules on every decision: no self-approval (A-06), a decision is refused once the quote has expired (A-07), and targets are measured in business days (A-08).
- **Contract-to-booking check.** Before a Closed Won deal is booked, the signed contract is compared with the Opportunity, the Quote and the Account.
  - Deterministic steps handle the standard text: a hash, a diff against the template, and regex extraction of numbers and dates.
  - An LLM reads only the clauses that changed, and it must quote its source.
  - Plain code runs 23 checks (C-01 to C-23) and returns **PASS / REVIEW / BLOCK**.
  - In Salesforce, a validation rule stops anyone booking until the latest check passes, or until a named Deal Desk user clears it with a reason code.

Definitions used below (from [DD-002 §6](docs/cards/DD-002_deal_desk_policy_v1.md)):
- **ARR_y** is the net recurring amount for contract year *y*, at run-rate. One-offs and overage are excluded.
- **Booked ARR** is ARR for year 1.
- **ACV** is the recurring amount invoiced over the term ÷ the term in years.
- **TCV** is the recurring amount invoiced over the term plus net one-off amounts.
- **Booking** means Booking Status is set to Booked on the Opportunity.

## Architecture
The LLM extracts and code decides. Only clauses that the deterministic pre-check can't recognise go to the LLM, and every value it returns must come with a snippet that matches the contract word for word.

```mermaid
flowchart LR
  R[("rules JSON<br/>v1.4 engine · v1.5 org")]

  subgraph Q["Quote review"]
    direction TB
    QE["DD-004 quote engine (Python)<br/>ARR / ACV / TCV, approvers"]
    QT["Salesforce Quote + lines"] --> F1["Flow DD_Route_Quote<br/>thresholds from Custom Metadata"]
    F1 -->|"Required Approvers"| QA["Quote Approval per role<br/>queues, in parallel"]
    QA --> D["Approve / Reject screen Flow<br/>A-06 · A-07 · A-08"]
    QE -.->|"parity 15/15"| F1
  end

  subgraph C["Contract-to-booking check (Python, offline)"]
    direction TB
    K["Signed contract text"] --> H["Hash vs template<br/>(DD-014)"]
    H --> DF["Diff + playbook variants"]
    DF --> RX["Regex / parser<br/>numbers, dates"]
    RX -->|"changed or unreadable<br/>clauses only"| L["LLM extraction, Mistral<br/>verbatim snippet required (DD-007)"]
    RX --> CMP["Comparator C-01 to C-23<br/>PASS / REVIEW / BLOCK (DD-008)"]
    L --> CMP
  end

  R --> QE
  R --> F1
  R --> CMP
  CMP --> CSV["CSV: checks + findings"]
  CSV -->|"sf data upsert bulk"| CC["Contract Check<br/>on the Opportunity"]
  CC --> G{"Booking gate<br/>validation rule"}
  G -->|"PASS, or cleared by Deal Desk<br/>with a reason"| B["Finance books"]
  G -->|"BLOCK / REVIEW not cleared"| X["Booking refused"]
```

Why the split, the environments and the data handling (GDPR, retention, where the LLM processes data) are covered in [06_architecture.md](docs/cards/06_architecture.md).

## Results
All numbers come from committed reports. The test set is 15 synthetic deals: 3 clean, and 12 with one planted error each. Every deal has an answer key that was written by hand before any code existed.

**Contract-to-booking check**, from [docs/test_report.md](docs/test_report.md) (rules v1.4, run R001):

| KPI | Definition | Result |
|---|---|---|
| K-09 catch rate | planted errors flagged with the right C-rule ÷ planted errors | **100%** (12/12) |
| K-10 false block rate | clean deals given BLOCK ÷ clean deals | **0%** (0/3) |
| K-11 finding precision | correct rule findings ÷ all rule findings raised | **100%** (17/17) |
| Recall, all rules | correct rule findings ÷ expected rule findings | **100%** (17/17) |
| Outcome match | PASS / REVIEW / BLOCK equal to the key | **15/15** |

**Deterministic first, LLM last:**

| Measure | Result | Source |
|---|---|---|
| Clauses read by the pre-check | 238 | DD-014 pre-check on the 15 deals |
| Clauses sent to the LLM | 3 (DL-10, DL-11, DL-12: one call each) | [docs/test_report.md](docs/test_report.md) |
| LLM calls on clean deals | 0 | same |
| LLM cost of the test-set run | €0.0047 (0.20 calls per contract) | same |
| Field accuracy, Mistral (mistral-small-latest) | 27/27 (100%), mean latency 1,190 ms | [reports/model_comparison.md](reports/model_comparison.md) |
| Field accuracy, Ollama llama3.1:8b (local) | 21/27 (78%), mean latency 10,297 ms | same |
| LLM spend, whole project so far | €0.0347 in the spend ledger (€0.0174 for the recorded fixtures); hard stop in code at €4, project cap €5 | same |

**Quote review and Salesforce:**

| Measure | Result | Source |
|---|---|---|
| Quote engine vs answer keys | 15 deals + 15 quote-only cases match (valid flag, blocking rule, approvers, booked ARR, ACV, TCV) | `tests/answer_keys.csv`, `tests/quote_keys.csv` |
| Salesforce routing vs the engine | **15 of 15** quotes give the same approvers or blocking rule | [docs/sf_parity_report.md](docs/sf_parity_report.md) |
| Salesforce manual tests | **62/62 PASS**: booking gate, approvals, routing per N-rule, Flow edge cases, booking queue and Finance export | [docs/sf_test_script.md](docs/sf_test_script.md) |
| Automated tests | 788 passing (`pytest -q`, offline, no network; run on every push by [GitHub Actions](https://github.com/raduteodoriu-stack/deal-desk-check/actions/workflows/tests.yml)) | `tests/` |

### Salesforce slice (screenshots)
The shots are listed in [docs/sf_screenshots/SHOT_LIST.md](docs/sf_screenshots/SHOT_LIST.md). Shots 01–08, 02b and 03b are record pages; 09 is the Setup list with all eight Flows active; 10 is the booking queue dashboard added with DD-010; 11 is the Superset page (DD-011); 12 is the n8n workflow (DD-009). The Flows themselves are drawn in [docs/sf_flows.md](docs/sf_flows.md): a [life-of-a-deal diagram](docs/sf_flows.md#life-of-a-deal) that follows one deal from a new quote to booking across all eight Flows, then one diagram per Flow, generated from the Flow files in [salesforce/force-app/main/default/flows/](salesforce/force-app/main/default/flows/) that are deployed to the org, so the diagrams can't drift from the build (a test fails if they do). The written spec is in [docs/sf_flow_spec.md](docs/sf_flow_spec.md).

| # | What it shows |
|---|---|
| [01](docs/sf_screenshots/01_quote_routing_preview.png) | Routing preview: Required Approvers on a quote before it is submitted |
| [02](docs/sf_screenshots/02_approvals_per_role.png) | One approval per role, each owned by its queue, all in parallel |
| [02b](docs/sf_screenshots/02b_approval_record.png) | What an approver sees: the rule that triggered the approval, the SLA target (1 business day), queue ownership, and the Approve / Reject / Change Owner / Sharing actions |
| [03](docs/sf_screenshots/03_approvals_decided_sla.png) | All four approved: named approver, decision time, and business days against each role's target (A-08 SLA, K-02 approval cycle time) |
| [03b](docs/sf_screenshots/03b_reapproval_on_change.png) | The AE changes a line after approval: every approval is Superseded and the quote goes back to Draft (A-05) |
| [04](docs/sf_screenshots/04_contract_check_block.png) | Contract Check with BLOCK and its findings (expected, found, contract text) |
| [05](docs/sf_screenshots/05_booking_refused.png) | Booking refused before the check is cleared |
| [06](docs/sf_screenshots/06_clearance_with_reason.png) | A named Deal Desk user clears a REVIEW with a reason code |
| [07](docs/sf_screenshots/07_booked_as_finance.png) | Finance books the cleared deal: the check still reads REVIEW, marked cleared, and the field history beside it shows who cleared and who booked, and when |
| [08](docs/sf_screenshots/08_ada_read_only.png) | The AE's view: she can see the check but can't edit or clear it |
| [09](docs/sf_screenshots/09_flows_active.png) | Setup → Flows: all eight `DD_` Flows active in the org (six record-triggered, one subflow, one screen Flow). Their logic is in [docs/sf_flows.md](docs/sf_flows.md) |
| [10](docs/sf_screenshots/10_booking_queue_dashboard.png) | Booking queue dashboard: ARR waiting by status, €990K waiting, oldest days (DD-010) |
| [11](docs/sf_screenshots/11_superset_deal_desk_health.png) | Superset "Deal desk health": K-01, K-02, K-06, K-08 headline numbers, monthly trends Jan–Nov 2026 (generated history) and the Salesforce booking queue (DD-011) |
| [12](docs/sf_screenshots/12_n8n_workflow.png) | n8n workflow (DD-009): Every 15 minutes, or on demand with Run now, it finds Closed Won deals that are not Booked and have a contract version that has not been checked, runs the check, saves the check and its findings to Salesforce, and posts the result to Slack and email. A check that fails 3 times is parked as REVIEW. A dry-run switch (`DD_DRY_RUN`) writes nothing. The workflow stops explicitly if Salesforce refuses a write. Nothing is booked automatically. See [n8n/README.md](n8n/README.md) |

## How to run
Everything except the Salesforce slice runs offline in Python. No API key is needed, because the LLM answers are replayed from recorded fixtures.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q
```

```bash
# Quote review (DD-004): one quote, then every test case as CSV for the Salesforce parity check
python -m dealdesk.review tests/deals/DL-01 --rules rules/deal_desk_rules_v1.4.json
python -m dealdesk.review --batch tests/deals tests/quotes --rules rules/deal_desk_rules_v1.4.json --csv out.csv

# Contracts (DD-006): generate the synthetic contracts from each deal's contract_spec.json
python -m dealdesk.contracts.generate --all

# Deterministic pre-check (DD-014): hash, diff, regex; writes llm_queue
python -m dealdesk.precheck --all

# LLM extraction (DD-007): replay recorded answers (0 EUR), then compare the two models
python -m extractor.run --all
python -m extractor.compare

# Comparator (DD-008): PASS / REVIEW / BLOCK for every deal, CSVs for Salesforce, docs/test_report.md
python -m dealdesk.compare --all
python -m dealdesk.compare tests/deals/DL-08     # one deal, every finding
```

The generate, pre-check, extraction and comparator steps also take `--check`, which fails if a committed output is stale.

Live LLM calls are for the owner only. They need a `.env` file, and `.env.example` lists the variables. To record new answers:
- Mistral: `python -m extractor.run --all --uv --live --record --runs 3`
- Ollama: add `--provider ollama`.

Only the queued clauses are sent, with known names and emails redacted.

**Claude skills (DD-012):** the repo is also a Claude Code plugin with two skills. Ask "review QT-07" or "is DL-08 ready to book?" and Claude runs the tested engine, then explains the answer: verdict, rule IDs, who acts next, ARR / ACV / TCV with their definitions. The code decides; the skills never decide, edit, approve, book or call a live LLM.

```bash
# install in Claude Code (from GitHub)
/plugin marketplace add raduteodoriu-stack/deal-desk-check
/plugin install deal-desk@deal-desk-check
# the skills run scripts/dd_skill.sh, which uses the repo's .venv (or python3 with requirements.txt installed)
scripts/dd_skill.sh quote QT-07          # the JSON the quote skill reads
scripts/dd_skill.sh contract DL-08       # the JSON the contract skill reads (replayed extraction, writes nothing)
```

Evals: `tests/test_skills.py` checks the skills' entry point against all 30 DD-003 answer keys offline; `evals/` holds 6 `claude plugin eval` cases with deterministic graders, including a prompt-injection contract. How to run them and the last result: [docs/skill_eval.md](docs/skill_eval.md).

**Salesforce (Developer Edition):**
- [salesforce/README.md](salesforce/README.md) covers the deploy and the Setup steps.
- [tools/sf/load_test_data.md](tools/sf/load_test_data.md) loads the test data.
- [tools/sf/import_checks.md](tools/sf/import_checks.md) imports the contract checks.
- [docs/sf_flow_spec.md](docs/sf_flow_spec.md) specifies the eight `DD_` Flows.
- [docs/sf_flows.md](docs/sf_flows.md) draws them from source; regenerate it with `python tools/sf/flow_to_mermaid.py` after any Flow change.

No Salesforce CPQ or Revenue Cloud is used: everything is built on standard Sales Cloud objects plus custom objects and fields.

## What this proves
Each line maps to a responsibility or requirement in a Business Operations / RevOps analyst role.

| Role requirement | Evidence here |
|---|---|
| Review quotes, keep approvals moving, structure non-standard terms | Policy with 13 N-rules and approval routing (DD-002); quote engine (DD-004); parallel queue approvals with business-day targets and the Approve / Reject screen (DD-005) |
| Check every closed-won deal against the signed contract before booking | Contract-to-booking check with 23 C-rules; booking gate validation rule; clearance by a named person with a reason code (DD-008, DD-005) |
| Salesforce admin: fields, layouts, validation rules, flows | 8 Flows, 14 validation rules, 6 permission sets, layouts, a quick action, and Custom Metadata generated from the rules JSON (`salesforce/force-app`); all eight Flows active in shot [09](docs/sf_screenshots/09_flows_active.png) and drawn from source in [docs/sf_flows.md](docs/sf_flows.md) |
| Price books and SKUs | Price book and SKUs (P-rules) loaded as Product2 / PricebookEntry; credit tiers and the committed vs overage split (DD-002 §2) |
| Reconcile numbers; ARR / TCV | ARR schedule, ACV and TCV to the cent against hand-worked examples; Salesforce routing reconciled with the engine 15/15 |
| AI workflows that remove manual work | LLM limited to the 3 of 238 clauses that rules can't read, with verbatim snippets and a spend cap; model comparison with a local fallback (DD-007) |
| Redesigned a commercial process end to end | Scope, policy, answer keys, build and tests in versioned cards, with 83 logged decisions (DEC-01 to DEC-83, cards DD-001 to DD-016) |
| Runbooks and system documentation | Load, import and test runbooks; Flow spec and generated Flow diagrams; manual test script with dated results |
| Claude skills and plugins | Two skills packaged as a Claude Code plugin over the tested engine, with an offline check on all 30 answer keys and a 6-case `claude plugin eval` suite with a prompt-injection case (DD-012) |
| AI-assisted development reviewed through a change process | Built with Claude Code. The owner reviewed and deployed every change, every rule change is versioned (v1.0 to v1.7), and every decision is logged |

## Known limits
- **Approval recall (DD-015, post-MVP).** An AE can't take back a quote that is In Review. If someone sets it back to Draft by hand, its approvals stay Pending in the queues. The Approve / Reject Flow refuses any decision on a quote that isn't In Review, so nothing is wrongly approved, but the queue isn't cleaned up. See DEC-53.
- **Rules version.** The Python engine and the committed reports run on rules **v1.4**. The Salesforce org runs **v1.5**, which differs only by the Spanish national holiday dates used for A-08 business days. There are no rule, threshold or approver changes.
- **Scope.** All data is synthetic, and the contracts are plain text, not scanned PDFs.
  - The comparator runs offline: its CSVs are loaded with `sf data upsert bulk`, not pushed by an integration. Orchestration (n8n), the Finance booking export and analytics were added after the MVP (DD-009, DD-010, DD-011): n8n now polls Salesforce every 15 minutes and writes the checks back itself (`n8n/README.md`).
  - The test set is small: 15 deals plus one extra case. Eight C-rules that no deal plants are proven by unit tests only.

## Decisions and cards
- Every design choice is logged with its options and the reason, as **DEC-01 to DEC-83**, in [docs/cards/DD-001_scope.md](docs/cards/DD-001_scope.md).
- The cards and their acceptance criteria are in [docs/cards/04_roadmap_cards.md](docs/cards/04_roadmap_cards.md).
- The policy is in [docs/cards/DD-002_deal_desk_policy_v1.md](docs/cards/DD-002_deal_desk_policy_v1.md). The JSON wins if the two disagree.

## Status
| Card | Title | Phase | Status |
|---|---|---|---|
| DD-001 | Scope & governance | MVP | Done |
| DD-002 | Policy & rules (v1.4; v1.5 adds holiday dates, v1.6 send-back codes, v1.7 K-08 definition) | MVP | Done |
| DD-003 | Test deal set & answer keys | MVP | Done |
| DD-004 | Quote engine (slim) | MVP | Done |
| DD-006 | Standard contract, clause playbook, generator | MVP | Done |
| DD-014 | Deterministic pre-check: hash, diff, regex | MVP | Done |
| DD-007 | LLM extraction for changed clauses | MVP | Done |
| DD-008 | Comparator & decision | MVP | Done |
| DD-005 | Salesforce thin slice: gate, approvals, Flows | MVP | Done |
| DD-013 | Portfolio (slim) | MVP | Done (pitch, interview Q&A and 30/60/90 plan deferred) |
| DD-012 | Claude skills (plugin + evals) | Post-MVP | Done (evals 6/6, `docs/skill_eval.md`) |
| DD-010 | Booking queue & Finance export | Post-MVP | Done |
| DD-011 | Analytics (dbt + Superset) | Post-MVP | Done |
| DD-009 | n8n orchestration | Post-MVP | Done (`docs/e2e_run.md`) |
| DD-015 | Approval recall | Post-MVP (improvement) | Deferred |
| DD-016 | Portfolio launch: GitHub and LinkedIn | Post-MVP (packaging) | In progress |

Progress is tracked as one GitHub issue per card on the project board.

## Repo layout
```
rules/        versioned policy (deal_desk_rules_vX.Y.json): the single source of truth
schemas/      contract_extraction_v1.2.json (extraction output contract)
docs/         cards (scope, policy, roadmap, test method, architecture), test and parity reports,
              Salesforce Flow spec, manual test script, screenshots
contracts/    standard template + clause playbook (DD-006)
dealdesk/     quote engine, contract generator, pre-check, comparator (DD-004, DD-006, DD-014, DD-008)
extractor/    LLM extraction, provider-agnostic (DD-007)
prompts/      versioned prompts
reports/      model comparison
tests/        deals, quotes, answer keys, recorded LLM fixtures + pytest
salesforce/   Salesforce metadata (SF CLI project, DD-005)
tools/        Salesforce loaders and parity check; GitHub issue bodies; skill eval helpers
.claude-plugin/  plugin manifest + marketplace (DD-012)
skills/       Claude skills: deal-desk-quote-review, contract-booking-check (DD-012)
evals/        claude plugin eval cases (DD-012)
scripts/      dd_skill.sh, the read-only entry point the skills call
```

## Principles
- Rules before code.
- Hand-written answer keys before code.
- Deterministic checks before AI.
- The LLM extracts; code decides.
- A human books.
- Synthetic data only.
- No secrets in git.

## Licence
MIT
