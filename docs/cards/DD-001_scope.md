# DD-001 — Scope & governance

## Purpose
Define what the Deal Desk & Contract-to-Booking Check covers in the MVP, who uses it, which decisions it makes, and which it never makes. Every later card builds on this one.

## Story
MoP Cloud sells platform subscriptions plus usage-based compute credits to research organisations in Spain, Portugal and France. Deal volume and complexity are growing: multi-year deals, step-ups, committed credits and non-standard terms requested by procurement. Today three things go wrong:

1. **Quotes leak margin.** AEs send quotes with discounts or terms nobody approved, because the approval rules live in people's heads.
2. **Approvals are slow.** Nobody knows who has to approve what, so quotes wait in inboxes and deals slip.
3. **Bookings don't match contracts.** The signed contract sometimes differs from the Opportunity: a different start date, an extra opt-out clause, different credits or payment terms. Finance finds this at month-end close, or worse, at renewal. ARR, commissions and revenue schedules end up wrong.

The deal desk fixes these with one written policy, an approval path the system works out automatically, and a check that compares every Closed Won deal with the signed contract before it is booked. The check is deterministic first (hash, template diff, regex). An LLM reads only clauses that changed or that the playbook does not recognise.

## What this card delivers
| # | Deliverable | Where | What it contains |
|---|---|---|---|
| 1 | Scope statement | This card: In scope / Out of scope | The MVP boundary and the deferred list, so every later card can be checked against it |
| 2 | Decision log | This card: Decisions | DEC-01 to DEC-83 with the option chosen and why. New decisions get the next DEC number here |
| 3 | Stakeholder map and RACI | This card: Stakeholders, RACI | Who needs what, and who is Responsible / Accountable / Consulted / Informed at each step |
| 4 | To-be process map | This card: Process map | The quote-to-booking flow the MVP implements, with the system steps and the human steps |
| 5 | Glossary | This card: Glossary | Each term links to its definition in DD-002, so there is one definition per term |
| 6 | Data protection note | This card: Data protection | What personal data is involved, where it is processed, what is sent to the LLM, and retention |
| 7 | Definition of done | This card: Definition of done | The checks every card must pass before its issue is closed |
| 8 | Repo and tracking | GitHub | Public repo `deal-desk-check`, one issue per card on the project board |

## Stakeholders
| Role | Needs | Uses |
|---|---|---|
| Account Executive (AE) | Fast, predictable approvals; knows upfront what needs approval | Quote approval status in Salesforce |
| Sales Manager / VP Sales | Price and discount approvals happen in CPQ, upstream of this deal desk | Informed of term approvals and booking status |
| Deal Desk (Business Ops Analyst) | One policy, one queue, evidence for every exception | Quote review, contract check results, booking gate |
| Finance / CFO | Bookings that match contracts; correct ARR and commission base | Booking status, check findings |
| Legal | Non-standard clauses routed to them | Approval requests for N-rules |
| Director of RevOps | Quote turnaround, discount trends, booking accuracy | Test report now; dashboard after the MVP |

## RACI
R = does the work · A = owns the outcome (one per row) · C = consulted · I = informed. "System" means the rules engine or a Salesforce Flow; it computes but never approves or books.

| Step | AE | Sales Mgr / VP / CRO | Deal Desk | Finance / CFO | Legal | Director RevOps | System |
|---|---|---|---|---|---|---|---|
| Build and submit the quote | R/A | I | I | | | | Validates Q-rules |
| Work out the approval path | I | I | A | | | | R (N-rules, A-02 to A-04) |
| Review large deals (A-02 CRO, A-03 CFO) | I | R/A (CRO) | C | R/A (CFO) | | | Routes |
| Approve non-standard terms (N-rules) | I | C | R/A for Deal Desk items | R/A for Finance/CFO items | R/A for legal items | | Routes |
| Mark Closed Won at last signature | R | A | I | I | | | Sets Booking Status = Checking |
| Run the contract check | | | A | I | | | R (pre-check, LLM, comparator) |
| Clear a REVIEW or BLOCK | C | C | R/A | C | C for C-17 | | Logs who, when, reason |
| Send a deal back to the AE (DD-010) | R (fixes) | I | A | R | | | Logs who, when, reason code; Task for the AE |
| Book the deal | I | I | C | R/A | | I | Gate enforces PASS or cleared |
| Change the policy (rules version) | C | C | R | C (A for discount bands and payment terms) | C | A | Tests re-run |

## Process map (to-be, MVP)
```mermaid
flowchart TD
  A[AE builds quote in Salesforce] --> B[Quote Flow: Required_Approvers__c from<br/>non-standard terms and TCV thresholds<br/>read from Deal_Desk_Rule__mdt<br/>price already approved in CPQ]
  B --> C{Approval needed?}
  C -- no --> E[Quote sent to customer]
  C -- yes --> D[One Quote_Approval__c per required role<br/>Deal Desk / Finance / CFO / CRO / Legal<br/>all approve in parallel]
  D -- all approved --> E
  D -- any rejected --> A
  E --> F[Contract signed by both parties]
  F --> G[AE sets Closed Won<br/>close date = last signature date]
  G --> H[Opportunity Flow: Booking_Status__c = Checking<br/>no check record yet]
  H --> I[Checker offline: pre-check → LLM on changed clauses → comparator]
  I --> J[Salesforce CLI bulk upsert:<br/>Contract_Check__c + findings, keyed by run]
  J --> K{Outcome of latest check}
  K -- PASS --> L[Ready to Book]
  K -- REVIEW --> R[Booking Status = Review]
  K -- BLOCK --> Q[Booking Status = Blocked]
  R --> M[Deal Desk reviews findings]
  Q --> M
  M -- clear with reason code<br/>Clear_Contract_Check permission --> L
  M -- send back --> N[AE fixes contract or Opportunity] --> I
  L --> O[Finance sets Booked, Book_Deal permission<br/>validation rule checks PASS or cleared]
```
As-is (for the before/after in DD-013): approvals by email or Slack with no written bands, contracts compared by eye or not at all, mismatches found at month-end close or renewal.

## In scope (MVP)
- New business, expansion (upsell) and renewal quotes for the products in the DD-002 price book.
- Term lengths of 12, 24 and 36 months (longer needs CFO approval), annual step-ups, and committed credits per contract year.
- **Quote review computation** (Python, offline): ARR schedule, ACV, TCV and the approver list from the rules file (DD-004).
- **Contract-to-booking check**: hash → template diff → regex extraction (DD-014) → LLM only for changed or unrecognised clauses (DD-007) → C-rules → PASS / REVIEW / BLOCK (DD-008).
- **Standard contract and clause playbook** with stable clause IDs; synthetic test contracts generated from them (DD-006).
- **Salesforce Developer Edition thin slice** (DD-005): price books, Quote discount approvals, Contract Check object, booking gate, record-triggered Flows. Checker results go in by CSV import.
- **Human booking step**: a named person clears REVIEW/BLOCK with a logged reason and sets Booking Status = Booked.
- **Offline testing** with JSON fixtures, scored by precision and recall per C-rule (05_test_method.md).

## Out of scope (v1)
- n8n orchestration and any Salesforce API integration (deferred, DD-009; built after the MVP, DEC-67 to DEC-72).
- Booking queue, override UI and Finance export beyond the gate itself (deferred, DD-010; built after the MVP, DEC-59 to DEC-62).
- dbt / Superset analytics (deferred, DD-011). The MVP reports K-09, K-10 and K-11 from the test report.
- Claude skills packaging (deferred, first add-on after the MVP, DD-012).
- PDF parsing and scanned documents. Contracts are plain text in v1. The C-20 page-sequence check stays; the text-layer check is deferred.
- Generating real contract documents, e-signature integration and redlining.
- Invoicing, revenue recognition (ASC 606 / IFRS 15) and real ERP integration.
- Commission calculation itself (only the booking data it relies on).
- Usage metering of credits (that belongs to the Credit Burn & Renewal Radar).
- Salesforce CPQ / Revenue Cloud, and with it **price and discount approvals**. They happen upstream at the quoting stage; the approved net price arrives with the quote (DEC-15). Standard Quotes are used to hold the data.
- Real customer data of any kind.

## Decisions the system makes vs never makes
| The system decides | A person always decides |
|---|---|
| Which approvals a quote needs (from the A-rules) | Whether to approve |
| Whether a contract matches the booking data (C-checks) | Whether to book, override or send back |
| ARR/ACV/TCV figures from the policy formulas | Changing the policy (versioned rules) |
| Flags for non-standard clauses | Whether a non-standard clause is acceptable |

## Decisions
| ID | Decision | Options | Decided |
|---|---|---|---|
| DEC-01 | Company | Reuse MoP Cloud / new fictional company | **Reuse MoP Cloud**: one end-to-end story with LeadFlow, RLR and MDH |
| DEC-02 | CRM | Real Salesforce Developer Edition / simulated | **Real Developer Edition, thin slice only** (DD-005). JSON fixtures stay the test source |
| DEC-03 | LLM for extraction | Mistral / Claude / provider-agnostic | **Provider-agnostic interface, Mistral by default** (EU processing). One comparison run against one other model on the same changed clauses: accuracy, cost, stability |
| DEC-04 | Booking ARR for step-up deals | Book Year-1 ARR + scheduled step-ups / book average ARR | **Book Year-1 ARR**, with step-ups kept in a contracted ARR schedule (see DD-002 §6) |
| DEC-05 | Committed credits in ARR | Count / don't count | **Count committed credits**; overage and pay-as-you-go never count |
| DEC-06 | Orchestration | n8n / Salesforce Flow only / Python only | **Salesforce Flow + Approval Process** for quote approvals and the booking gate. n8n deferred (DD-009; built after the MVP, DEC-67 to DEC-72: n8n runs the contract check, Flows stay the gate) |
| DEC-07 | Analytics | PostgreSQL + dbt + Superset / Power BI / Snowflake trial | **Deferred** (DD-011). When built: PostgreSQL + dbt + Superset (confirmed by DEC-65 B) |
| DEC-08 | Repo | `deal-desk-check` (public, MIT) | The owner creates it and runs git/gh locally |
| DEC-09 | Currency | EUR only / EUR + USD | **EUR only** in v1; a USD contract against an EUR quote is a C-check failure |
| DEC-10 | Where the Salesforce gate sits | Block Stage = Closed Won / block Booking_Status__c = Booked | **Block Booked.** Closed Won is set at signature (C-22 needs close date = last signature date); the check runs on the signed contract, then gates booking |
| DEC-11 | Test set size | 20 / 15 / 10 deals | **15**: 12 with exactly one planted error, 3 clean |
| DEC-12 | ID for the deterministic pre-check card | Renumber DD-007+ / new ID | **DD-014**, built before DD-007; no references break |
| DEC-13 | Precision KPI | K-11 in rules v1.1 / test report only | **K-11 in rules v1.1** (finding precision, test set) |
| DEC-14 | Short non-renewal notice | Add "< 60 days" to N-06 in v1.1 / leave the gap | **Add in v1.1**: notice < 60 days → Deal Desk (replaced in v1.2 by segment bands) |
| DEC-15 | Price and discount approvals | Route here / compute only / out of scope | **Out of scope (v1.3).** Owned by CPQ at the quoting stage. This deal desk approves terms, contract language, rebates, volume commitments and deal size (A-02/A-03) |
| DEC-16 | Quote validation severity | Block by owner / block all / block by impact | **Block by impact (v1.4).** Q-01, Q-06, Q-07, Q-08, Q-10 block; CPQ product setup (Q-02 to Q-05, Q-09) warns; discount data checks Q-11 and Q-12 warn and are kept on record with who approved the discount in CPQ |
| DEC-17 | Free months and bonus credits in contract values | ARR at run-rate, TCV invoiced / plus concession value | **ARR at the full yearly rate; TCV and ACV on what is invoiced; free months and bonus credits reported as a separate concession value (v1.4)** |
| DEC-18 | Segment for expansions and renewals without a platform line | Contract amended / account default / require platform line | **The specific contract amended or renewed (v1.4)**, through `amended_contract_ref` / `Amended_Contract__c`, never an account-wide lookup; missing or inactive → Q-10 blocks |
| DEC-19 | DD-006 contract and playbook model | Per decision: A / B / C (see DD-006) | **A for all five:** plain-text contracts with page markers (PDF post-MVP); clause-library IDs in headings; one fixed format per slot type; allowed variants as fixed wording with slots, matched by hash; English with ES / PT / FR governing-law variants |
| DEC-20 | DD-014 pre-check model | Per decision: A / B / C (see DD-014) | **A for all five:** template patterns with typed slot captures (fingerprint kept as evidence); word-level diff; only changed, unrecognised or unreadable clauses go to the LLM; deterministic injection screen before any LLM call (C-21); strict slot parser, unreadable values go to the LLM |
| DEC-21 | DD-007 LLM extraction model | Per decision: A / B / C (see DD-007) | **A for all six:** provider JSON mode + local schema check + up to 2 repairs; one call per changed clause; verbatim snippet check (unverified → C-19); known names, VAT IDs and emails redacted before sending; small Claude model as the one comparison (synthetic data only, 3 runs); recorded fixtures for tests, live calls only with `--live`. Spend guard at €4 under the €5 cap |
| DEC-22 | DD-008 comparator and decision | Per decision: A / B / C (see DD-008) | **A for all seven:** expected = approved quote terms where an approval is recorded, else standard; one finding per rule per item with expected, found, page and snippet; every failing rule reported, known knock-ons tagged `follows_from`; empty field → `not_evaluable` + C-19 REVIEW, but an absent clause in a complete contract is judged; C-02 normalise + similarity (≥ 0.90 REVIEW, below BLOCK), C-03 exact after normalising; C-22 on calendar quarters (stated assumption, no rules change); two CSVs for DD-005 linked by `Check_Key__c` / `Finding_Key__c` (External IDs added to DD-005 A) | Approved exceptions pass and unapproved ones block; Finance sees exactly which line is wrong; nothing guessed or hidden; re-imports don't duplicate |
| DEC-23 | DD-005 Salesforce thin slice | Per decision: A / B / C (see DD-005) | **B for decision 1, A for decisions 2 to 6:** parallel approvals, one `Quote_Approval__c` per required role, each with a one-step Approval Process on that role's queue, quote Approved only when all are approved and Rejected if any is; DD-008 results loaded by Salesforce CLI bulk upsert on `Check_Key__c` / `Finding_Key__c`, with `Deal_Id__c` (External ID) on Opportunity; Closed Won only sets Booking Status = Checking, the import creates the check record (no placeholder); Deal Desk alone clears REVIEW / BLOCK through the `Clear_Contract_Check` custom permission with a reason code, never the Opportunity owner, and Finance books with `Book_Deal`; thresholds generated from the rules JSON into `Deal_Desk_Rule__mdt`; scripted parity test of Flow approvers against DD-004 | Approvals run in parallel as the rules require, so a quote waits for the slowest approver, not the sum (DL-01: 2 business days, not 5); re-imports never duplicate; the JSON stays the only rules source; two people (Deal Desk, then Finance) see every cleared BLOCK before it is booked. About half a day more build (DD-005 3.5 days) |
| DEC-24 | DD-003 drafting: credit discount beyond the tier, sub-5% cap with CPI wording, figures for invalid quotes | Per decision: A / B / C (see DD-003) | **C, A, A:** a credit discount beyond the tier is a % off the applicable list (DL-05 year 3 = 171,000); CPI is unknown at quote time, so the fixed cap % decides N-05 (DL-03 → Deal Desk + Finance); invalid quotes carry no figures |
| DEC-25 | DD-004 engine edge cases the card didn't cover | Per decision: A / B (/ C) (see DD-004) | **A for all three:** an expansion with its own platform line but no `amended_contract_ref` blocks under Q-07 (nothing to co-term against); a SKU not in the price book is a Q-02 warning, counted in TCV as a one-off at stated net and kept out of ARR; a term the engine can't classify goes to Legal only and doesn't trigger A-04 (not an N-rule) |
| DEC-26 | DD-006 page layout | A. Each clause on a fixed page, pages padded to 55 lines / B. Clauses flow onto the next page | **A:** the same page always holds the same clauses, so a missing page always loses the same fields (DL-14 page 4: CL-UPL-01, CL-OPT-01, CL-CRD-01, CL-BON-01) and inserting or removing a clause never moves another |
| DEC-27 | DD-006 generated contracts in git | A. Commit `contract.txt` and `contract_manifest.json` per deal / B. Generate them in tests only | **A:** DD-014 and DD-007 read stable files, wording changes show as diffs in review, and a test fails if a committed contract is stale |
| DEC-28 | Not used | — | Number skipped: the DD-014 build decisions were raised as DEC-29 and DEC-30, and the owner approved them under those IDs. Left empty so the IDs in the DD-014 card and the approval stay the same |
| DEC-29 | DD-014 pre-check reference data (which field a slot fills, what a fixed wording means as a value, injection phrases) | A. New `contracts/precheck_v1.json` / B. Add to `playbook_v1.json` (playbook v1.1) / C. In code | **A:** kept as data, not code, and the signed-off playbook and the 15 specs stay at v1; a test fails if the file names a clause, variant, slot, field or phrase that isn't in the DD-006 files or schema v1.2 |
| DEC-30 | DD-014 pre-check outputs in git | A. Commit `precheck_extraction.json` and `precheck_report.json` per deal / B. Generate them in tests only | **A:** same as DEC-27: DD-007 and DD-008 read stable files, behaviour changes show as diffs in review, and a test fails if a committed output is stale |
| DEC-31 | DD-007 comparison model and LLM cost | A. Small Claude model (DEC-21 decision 5) / B. Free setup: Mistral free "Experiment" API plan by default, a local Ollama model as the comparison | **B (owner's choice):** 0 EUR in practice; the Ollama run never leaves the computer; the Experiment plan may use requests for training, acceptable only because all data is synthetic. Same comparison method (3 runs, accuracy, snippets, stability, cost, latency); `extractor/ollama.py` replaces `anthropic.py`; the €4 spend guard stays |
| DEC-32 | DD-007 unreadable-value test case | A. UV-01 built in memory from DL-03 ("forty-five (45) days") / B. New DL-16 deal | **A:** DL-03 already has 45-day terms, so only the format changes; no new deal and the signed-off DD-003 set and keys stay closed |
| DEC-33 | DD-007 opt-out date (DL-11) | A. LLM reads `opt_out_month`, code derives the date / B. LLM computes the date from the start date / C. Leave the date empty | **A:** same rule as DD-014 (`precheck_v1.json`); the LLM never does date arithmetic |
| DEC-34 | DD-007 expected values for scoring | A. `tests/llm_expected.json`, hand-written from the signed specs / B. Score on the DD-008 outcome only | **A:** gives per-field accuracy for the model comparison; adds values, changes no key |
| DEC-35 | DD-007 outputs in git | A. Commit `llm_report.json` and `extraction.json` per deal with a staleness test / B. Generate in tests only | **A:** same as DEC-30: DD-008 reads stable files and changes show as diffs |
| DEC-36 | DD-007 Ollama comparison model | A. `llama3.1:8b` / B. `llama3.2` (3B) / C. `mistral` (7B) | **A:** a different vendor from the default, so the comparison says more; set in `.env` as `OLLAMA_MODEL` |
| DEC-37 | DD-007 injection claims made by the LLM | A. C-21 only when the DD-014 screen also matches the quoted words; otherwise a reviewer note / B. Flag every LLM claim / C. Drop the LLM injection field / D. Tighten the prompt (extract_v2) | **A:** llama3.1:8b called DL-12's ordinary liability wording "instructions" in 3 of 3 runs, a false C-21 that lowers K-11. Contracts come from internal teams and systems, so real injections should be rare (owner). Clauses the screen matches are never sent, so in practice an LLM claim is a note (`injection_claim_unconfirmed`) and only the screen raises C-21 |
| DEC-38 | DD-008 changed clause whose LLM values all equal the standard | A. REVIEW, never PASS / B. Trust the values | **A:** DD-014 saw the words change, so the meaning changed or a person checks. llama3.1:8b read DL-10's "including Compute Credit rates" as platform + support only, which would have passed C-14. Keeps the DD-007 promise that a wrong answer can't become a PASS |
| DEC-39 | DD-007 Mistral access after HTTP 402 (`billing_no_api_budget_configured`) | A. Add the minimum Mistral credits, Mistral stays default / B. Ollama only for now / C. Switch to another free provider | **A (owner's choice):** the Experiment plan's API needed billing in practice. The owner added the minimum credits; spend is tracked in `logs/llm/spend.jsonl`, guard at 4 EUR, cap 5 EUR. Same method as DEC-31 |
| DEC-40 | DD-007 renewal cycles missed on DL-10 with prompt v1 | A. Prompt `extract_v2`: general counting rule in the cycles field help, re-record both models / B. Accept the miss and test only the planted rule's fields / C. Code fills cycles from the phrase "On the first renewal" | **A (owner: the tool must be useful):** both models missed it 3 of 3 with v1, which would add a C-19 to DL-10 that the key doesn't have. B moves a known gap to DD-008; C can misread a rewritten clause that keeps the phrase. Rule added after seeing v1 answers, documented; v1 results kept in `reports/model_comparison_extract_v1.md` |
| DEC-41 | DD-008 UV-01: a value written as words plus digits ("forty-five (45) days") in a changed clause | A. REVIEW under DEC-38 / B. Format-only change exempt from DEC-38: PASS when the value matches / C. Don't score UV-01 in DD-008 | **B (owner's choice; A was recommended):** a number written in words and digits is a drafting convention, not a change of meaning. Carve-out is narrow and deterministic: every diff hunk must be one slot written as number words plus the same digits, the words must spell the number, and the LLM value must equal it; the value is still checked by its own rule (Net 60 written that way still blocks C-11). Any other rewording stays REVIEW under DEC-38. UV-01 key in `tests/extra_keys.csv`, outside K-09 to K-11 |
| DEC-42 | DD-008 which outputs are committed | A. Per-deal `contract_check_result.json` + `docs/test_report.md`; CSVs in `out/` (git-ignored) / B. Also commit the CSVs with a fixed run time / C. Report only | **A:** same pattern as DEC-30 and DEC-35; findings readable on GitHub, a test fails on stale outputs; CSVs carry a real run time and are rebuilt with one command for DD-005 |
| DEC-43 | DD-008 signature block present but name or date blank | A. C-01 BLOCK, unsigned / B. C-19 REVIEW like any unreadable field | **A:** matches the planted-error catalogue (customer signature missing → C-01); an unsigned contract never softens to REVIEW. A missing signature page still gives C-19 + C-20 |
| DEC-44 | DD-005 how the configuration reaches the org | A. Hybrid: data model (objects, fields, validation rules, custom permissions, permission sets, queues, Custom Metadata) written as source and deployed with the CLI; Flows and Approval Processes built in Setup from a spec, then retrieved / B. Everything as source / C. Everything clicked in Setup, then retrieved | **A:** about 3 hours of field clicking saved and API names match the DD-008 CSVs exactly; Flows are where untested hand-written XML is fragile and are what the owner demos, so they are built by hand from `docs/sf_flow_spec.md` |
| DEC-45 | DD-005 quote fields the card missed | A. Add the fields every routed rule and Q-01 need (Quote: `Quote_Key__c`, `Quote_Date__c`, `Start_Date__c`, `End_Date__c`, `Term_Months__c`, `Deal_Type__c`, `Opt_Out_At_Month__c`, `Uncapped_Liability__c`, `MFN__c`, `Custom_SLA_Credits__c`, `Custom_Data_Residency__c`, `Currency_Code__c`; line: `Bonus__c`, `Free_Months__c`, `Line_No__c`, `Line_Key__c`; Contract: `Contract_Ref__c`, `Platform_SKU__c`; Account: `Account_Ref__c`, `Academic_Verified__c`) / B. Keep the card list, parity only on rules Salesforce can see / C. Route those rules offline and load the result | **A:** parity covers all 15 quotes and every N-rule (QT-05/06 N-03, QT-09 N-13, QT-13 N-06 would fail under B); deployed as source, so near-zero extra effort. `Currency_Code__c` is text because the org stays single-currency (multi-currency can't be switched off) |
| DEC-46 | DD-005 when routing runs and what A-05 does | A. `Required_Approvers__c` recalculated on every quote or line save (preview); `Quote_Approval__c` records created only at Status = Needs Review; a price, quantity, term or date change after submission supersedes them and returns the quote to Draft / B. Create approval records on every save / C. Compute only on submit | **A:** the AE sees the approvers before submitting, the parity test reads the field without submitting, and drafts create no approval records. Same pattern for blocking rules: `Quote.Blocking_Rule__c` shows the rule on a draft, and the validation rules stop the quote leaving Draft |
| DEC-47 | DD-005 how approvers decide (A-06 and the quote roll-up) | A. Keep the classic Approval Processes and add an Apex trigger on `Quote_Approval__c` / B. Replace them with an "Approve / Reject" screen Flow on each `Quote_Approval__c`, owned by the role's queue / C. Keep the spec and test it | **B:** Salesforce's Order of Execution says flows and custom validation rules don't run again after a workflow-style field update, so an Approval Process field update could skip both the roll-up and the A-06 check. The screen Flow saves normally: the A-06 validation rule blocks the quote owner, Flow 4 rolls up, no code. Approvals stay parallel (one record per role). `Quote_Approval__c` becomes a lookup to Quote so it can be queue-owned. Loses the standard Approval History; field history on Status, Approver, Decided At and the comment is the audit trail |
| DEC-48 | DD-005 Spanish holidays in A-08 business days | A. Holiday dates in the rules JSON (v1.5), generated into Custom Metadata, subtracted by the Flow / B. Business Hours + Holidays in Setup and Apex `BusinessHours.diff` / C. Weekdays only | **A:** no code, the JSON stays the only source, and reporting (K-01, K-02) can reuse the list. Rules v1.5 is data only: the ten national holidays common to every region, 2026 to 2028; regional, local and Sunday-moved days excluded. Example: submitted Fri 3 Dec 2027, decided Thu 9 Dec 2027 = 2 business days, not 4. The owner checked and approved the 2026 to 2028 dates; each Q4 a new rules version adds the next year (a test fails when it is missing) |
| DEC-49 | DD-005 how Flow 1 `DD_Route_Quote` (about 120 elements) reaches the org | A. Click it in Flow Builder as DEC-44 A planned / B. Claude writes Flow 1 as source, the owner deploys and reviews it in Flow Builder and clicks Flows 2 to 7 / C. All seven Flows as source | **B:** about an hour instead of a day, and a typo in 120 hand-clicked elements would surface only as a parity miss. The parity check still proves Flow 1 against the hand-written DD-003 answer keys; the owner's clicking goes into the Flows that show admin judgement (before vs after save, queues, the screen Flow, fault paths). Changes DEC-44 A for this one Flow only. Example: QT-05 needs N-03 twice (> 36 months to CFO, non-standard length to Deal Desk) plus A-04, about 40 elements in the clicked version |
| DEC-50 | DD-005 where the parity result lives | A. DD-008 comparator keeps the parity block in test_report.md / B. Parity writes its own docs/sf_parity_report.md, test_report.md links to it / C. Rerun parity by hand after every comparator run | **B:** one owner per report; the comparator rewrote test_report.md and wiped the 15/15 parity table, B makes that impossible |
| DEC-51 | DD-005 what the Approve / Reject Error screen shows when the save fails | A. Pre-check A-06 and the reject comment in Flow 7 before saving / B. A formula `fxFaultReason` keeps only the validation rule's message, falling back to the full fault message / C. Leave the raw `$Flow.FaultMessage` | **B:** the approver reads one plain sentence ("Say why you reject: the comment is required.") instead of an API error; the rules stay in the validation rules, so there is one place to change them |
| DEC-52 | DD-005 what happens to earlier approvals on resubmit and on reject | A. Flow 2 supersedes every earlier non-Superseded approval on submit, and Flow 4 supersedes the other Pending siblings on reject / B. Flow 4 only / C. Leave them | **A:** the quote shows only the current round's decisions, old approvals stay as history, and an approver can't act on a quote that is already Rejected |
| DEC-53 | Approval recall (AE takes back an In Review quote) | A. Add a follow-up card and do it after the MVP / B. Build it in DD-005 now (R1 Status-to-Draft path in Flow 2, or R2 Recall action) / C. Leave it | **A:** DD-005 closes first; recall becomes post-MVP card DD-015 with R1 / R2 / R3 still open. Until then: changing a term supersedes the approvals (A-05); setting the quote back to Draft by hand leaves them Pending, but Flow 7 refuses a decision on a quote that isn't In Review |
| DEC-54 | DD-013 architecture diagram format | A. Mermaid in the README (renders on GitHub, lives in git, diffable) / B. Drawn image (draw.io / Excalidraw PNG) / C. Both | **A:** one source of truth that changes with the code and costs nothing to maintain; an image can be added later if a slide needs one |
| DEC-55 | DD-013 evidence for the Salesforce slice | A. 6 to 8 screenshots the owner takes from a written shot list / B. A short screen recording / C. Both | **A:** screenshots are quick to take, readable on GitHub without playing anything, and each one maps to a passed test in `docs/sf_test_script.md`; a recording stays optional for the interview |
| DEC-56 | DD-013 Flow evidence (widens DEC-55) | A. Add Flow Builder canvas shots for the three Flows that carry the policy / B. One canvas per Flow, all eight / C. Record pages only | **A** (owner asked for Flow shots): `09_flow_route_quote.png` (Flow 1 routing, one readable crop because it has about 120 elements), `10_flow_quote_after_save.png` (Flow 2 submit, supersede, approvals per role), `11_flow_approval_decide.png` (Flow 7 queue, expiry and open checks, fault path). They show that the automation was built by hand; the other five Flows stay documented in `docs/sf_flow_spec.md` and in source |
| DEC-57 | DD-013 shot 03 content (refines DEC-55) | A. Approvals decided with business days vs target (A-08) / B. AE refused by the queue check (A-06) / C. Re-approval on change (A-05) / D. Policy block before approval (N-08) / (was: reject without comment) | **A + C** (owner): `03_approvals_decided_sla.png` replaces `03_reject_needs_comment.png`, and `03b_reapproval_on_change.png` is added. They show the SLA and the version control a deal desk lead looks for; the reject-comment rule stays proven by T-B25. Owner also added `02b_approval_record.png` (one Pending approval as the approver sees it: rule, SLA target, queue owner, actions). Shot set: 10 record pages + 3 Flow canvases, plus optional 09b. Quote layout's Quote Approvals related list gains Business Days and Target Business Days |
| DEC-58 | DD-013 Flow evidence, revised (replaces the three canvas shots of DEC-56) | A. Diagrams generated from the Flow source, plus one Setup → Flows list shot / B. Canvas shots stitched from several crops / C. Screen recording of the canvases | **A** (owner; the canvases don't fit a screen readably): `tools/sf/flow_to_mermaid.py` reads the eight `DD_*.flow-meta.xml` files and writes `docs/sf_flows.md` (inventory table and one Mermaid diagram per Flow); a test fails if the document is out of date or drops an element or connector. `09_flows_active.png` shows all eight active in the org. Shots `09_flow_route_quote.png`, `10_flow_quote_after_save.png`, `11_flow_approval_decide.png` and optional 09b are dropped, so the list is 11 shots: 10 record pages + 1 Setup page. Why: the diagrams come from the deployed files, so they can't drift from the build, and they stay readable on GitHub |
| DEC-59 | DD-010 what Finance and Deal Desk look at | A. Opportunity list view "Booking queue" + one summary report with a chart / B. List view only / C. Report and dashboard only | **A:** the list view is the daily inbox, the report gives ARR waiting by status and the oldest deal; adds Latest Check Reason, Queue Entered At, Days in Queue and Next Owner on the Opportunity |
| DEC-60 | DD-010 how the blocking reason reads | A. Rule codes only / B. Comparator writes a one-line Summary per check, Flow 5 copies it to the Opportunity / C. A Flow builds the text from the findings | **B:** deterministic and tested, no Flow loops; e.g. "C-11 payment terms days: expected 30, found 60" |
| DEC-61 | DD-010 actions and the log | A. Two screen-Flow actions (Book deal, Send back to AE) + a Booking Event row per status change / B. Same actions, field history only / C. No actions | **A:** a confirmation before booking, a reason code on every send-back, an audit trail Finance can report on and the data for K-07 and K-08. Knock-on: rules v1.6 adds `send_back_reason_codes` (data only) |
| DEC-62 | DD-010 Finance export and reconciliation | A. ARR_Y1 to ARR_Y4 on the Opportunity + `tools/sf/booking_export.py` (Finance CSV + three-way reconciliation report) / B. Report export compared by eye / C. Script only, schedule outside Salesforce | **A:** a repeatable month-end file that proves Salesforce = export = DD-004 engine; the dbt leg comes with DD-011. Card change approved with it: DD-010 no longer waits for DD-009, and DD-009 moves to last |
| DEC-63 | DD-011 how data reaches Postgres | A. `extract_sf.py` (SOQL via sf CLI) → `load_raw.py` → schema `raw` (text) → dbt / B. Hand-exported CSVs as dbt seeds / C. dbt reads the repo JSON | **A:** the standard ELT shape, re-runnable each month, tested offline on replayed queries; only A can prove Salesforce = reporting |
| DEC-64 | DD-011 data volume | A. ~200 generated quotes Jan–Nov 2026 through the DD-004 engine, Postgres only, `source = synthetic_history` / B. The 15 test deals only / C. History loaded into Salesforce too | **A:** trends need history; routing and money are real engine results, timings are stated assumptions with two planted patterns; the reconciliation reads Salesforce rows only |
| DEC-65 | DD-011 dashboard tool | A. Metabase / B. Superset in Docker (DEC-07) / C. Static page from dbt | **B:** the job description names "Snowflake, dbt, Superset"; keeps DEC-07. Power BI Desktop doesn't run on macOS |
| DEC-66 | DD-011 K-08 Days to book | A. From `Queue_Entered_At__c` (Closed Won stamp) to booking date, rules v1.7 / B. Move synthetic close dates into 2026 / C. Keep, "n/a" for org deals | **A:** measures the real queue time (Close Date is AE-editable; synthetic close dates are after the bookings). Definition change only, logged in rules v1.7 |
| DEC-67 | DD-009 what starts a check | A. n8n polls every 15 min with SOQL (Closed Won, not Booked, newest contract version unchecked) / B. Salesforce Flow → n8n webhook / C. Run by hand in n8n | **A:** nothing inbound to the laptop, a missed poll is caught by the next; B needs a public tunnel |
| DEC-68 | DD-009 how n8n runs the Python check | A. Small HTTP service (`python -m dealdesk.pipeline`, Docker `dd-check`) / B. Execute Command node / C. Rules rewritten in n8n Code nodes | **A:** the tested DD-008 code is what runs; B is off by default in n8n 2.x and the image has no Python |
| DEC-69 | DD-009 Salesforce sign-in | A. External Client App, OAuth 2.0 code flow with PKCE / B. JWT bearer + certificate / C. sf CLI inside the service | **A:** current Salesforce way (new Connected Apps off by default since Spring '26), refresh token stored encrypted by n8n. Note: n8n's credential requests the `full` scope, so the app offers it |
| DEC-70 | DD-009 where the contract lives, checked once | A. File (ContentVersion) on the Opportunity, corrections as new versions, `Contract_Version_Id__c` on the check / B. Long text field / C. Files on disk | **A:** standard object, idempotent per version, version history is the audit trail |
| DEC-71 | DD-009 notifications | A. Slack incoming webhook / B. Gmail SMTP / C. Salesforce Task | **A + B (owner):** one line per result with a link to the deal, in #deal-desk and by email; secrets only in `.env` / n8n credentials |
| DEC-72 | DD-009 LLM inside the pipeline | A. Replay the recorded answer while the clause is unchanged, else Mistral live under the €4 guard / B. Always live / C. Replay only | **A:** re-runs of the test contracts cost €0; a new clause is still read; `DD_LLM_LIVE=0` sends it to REVIEW instead |
| DEC-73 | DD-012 what a skill does | A. Thin skill: Claude runs the tested Python (`python -m dealdesk.skill`) and explains the JSON / B. Policy in SKILL.md, Claude reviews itself / C. MCP server | **A:** keeps "the LLM extracts, code decides"; the tests cover what runs; Claude only explains and names the next step |
| DEC-74 | DD-012 which skills | A. Two: `deal-desk-quote-review`, `contract-booking-check` / B. + test-deal generator / C. + rule-change skill | **A:** both jobs of the project in 1.5 days; B and C possible later cards. The card's generator item removed (DD-003 keys were hand-written) |
| DEC-75 | DD-012 where the plugin lives | A. Repo root is the plugin (`.claude-plugin/plugin.json` + `marketplace.json`, `skills/`) / B. `plugin/` subfolder with a copy of the engine / C. `.claude/skills/` only | **A:** no duplicated code; installable from GitHub with `/plugin marketplace add` |
| DEC-76 | DD-012 evals | A. Offline pytest on all 30 DD-003 cases + 6-case `claude plugin eval` with deterministic graders, 1 run, no baseline, $3 ceiling / B. All 30 cases, 3 runs, baseline / C. pytest only | **A:** proves the answers and that Claude picks and reports the skill correctly, at minimal spend |
| DEC-77 | DD-012 LLM step in the contract skill | A. Replay recorded Mistral answers, live off (`DD_LLM_LIVE=0`), unrecorded clause → REVIEW / B. Live Mistral under the €4 guard / C. Claude extracts, `verify.py` checks snippets | **A:** €0 per run, same results as DD-008 |
| DEC-78 | DD-016 track the launch as a card | A. New card DD-016 / B. Reopen DD-013 / C. No card | **A:** keeps "no build outside a card"; DD-013 stays as signed off |
| DEC-79 | DD-016 name Seqera in the public LinkedIn post | A. No; neutral wording, the repo keeps "pricing structure modelled on Seqera's public pricing" / B. Name it once / C. Tag Seqera | **A:** no use of the brand in public outreach; the application names Seqera |
| DEC-80 | DD-016 README change | A. "In 60 seconds" block on top, body kept / B. Rewrite shorter, detail to docs/ / C. Badges only | **A:** results above the fold, deep detail and Notion links kept |
| DEC-81 | DD-016 LinkedIn format | A. Text post + one image now, PDF carousel a week later / B. Carousel first / C. Link-only post | **A:** fast to ship; links in the first comment for reach |
| DEC-82 | DD-016 test badge | A. GitHub Actions runs pytest on every push, live badge / B. Static badge | **A:** the test count becomes something a reviewer can click and check |
| DEC-83 | DD-016 extras and order | A. Release v1.0, CI, social preview, demo script, case study, rollout section, Notion refresh, carousel; no GitHub Pages / B. Pages landing site too | **A:** most value per hour; the Notion page already is the landing page |

## Glossary
One definition per term, kept in DD-002. This list only points to it.
| Term | Meaning in one line | Definition |
|---|---|---|
| ARR_y / contracted ARR schedule | Net recurring amount for contract year y, at run-rate | DD-002 §6 |
| Booked ARR | ARR_1 for new business; ARR_1 of added lines for expansions | DD-002 §6 |
| Contracted step-up | ARR_y − ARR_(y−1); recorded in the schedule, not a new booking | DD-002 §6 |
| ACV | Recurring amount actually invoiced over the term ÷ term years; one-offs excluded (v1.4) | DD-002 §6 |
| Concession value | Free months at run-rate plus bonus credits at applicable list; reported, never in ARR/ACV/TCV | DD-002 §6 |
| TCV | Net recurring actually invoiced over the term plus one-offs; overage excluded | DD-002 §6 |
| Applicable list | List price after credit tier or academic price, before discount | DD-002 §2 |
| Booking / booking date | Booking Status set to Booked by a named person / the date that happens | DD-002 §6 |
| Close date | Date of the last signature | DD-002 §6 |
| Opt-out | Termination for convenience at an anniversary (N-07) | DD-002 §7 |
| Credit rollover | Unused committed credits carried into the next year (N-08) | DD-002 §7 |
| PASS / REVIEW / BLOCK | Contract check outcomes and their precedence | DD-002 §8 |

## Data protection (GDPR)
- **Personal data in scope:** signatory names and titles, billing contact names and emails, VAT IDs of sole traders. The MVP uses synthetic data only.
- **What goes to the LLM:** only the text of clauses the pre-check marks `changed` or `unrecognised`. Signature blocks, contact details and Account data are never sent. Regex handles those fields locally.
- **Where it is processed:** the engine runs locally. The default LLM is Mistral's API, chosen for EU processing. For real use, confirm the provider's current processing region, retention and training-use terms in its data processing agreement before sending anything.
- **Logs:** raw LLM output and run logs stay local (`logs/`, git-ignored). Only recorded synthetic fixtures are committed.
- **Retention (real use):** signed contracts and check results kept 7 years for audit, or under the company retention policy; LLM request logs kept 30 days.
- **Access:** in Salesforce, only Deal Desk and Finance can see check findings and clear or book; AEs see their own deals.

## Governance
- The policy owner is the Director of RevOps, with the CFO as co-approver for any change to discount bands or payment terms.
- Rules are versioned (`deal_desk_rules_vX.Y.json`). Changes go through a pull request labelled `rule-change` with a change note, and the test set is re-run before merge.
- Every approval and override is logged with who, when, which rule and why.
- Salesforce permissions: AEs see their own quotes; Deal Desk and Finance can clear a check; Finance sets Booking Status = Booked (Deal Desk as named deputy, logged under A-06).
- Progress is tracked as one GitHub issue per card on a GitHub Project board; every change lands through a pull request that references its card.

## Definition of done (every card)
- [ ] Every acceptance criterion on the card is ticked, and the matching GitHub issue checklist matches
- [ ] `pytest -q` passes; any answer-key change is explained in `tests/CHANGES.md`
- [ ] No rule value is changed without a new rules version and a change-log entry
- [ ] The change is merged through a pull request that names the card and closes its issue
- [ ] README status table updated
- [ ] No secrets, tokens or real personal data in the diff

## Success measures (portfolio)
Measured on the synthetic test set. These are not claims about real impact.
- 100% of planted booking-blocking errors caught (K-09 recall); a false-positive BLOCK rate of 10% or less on clean deals (K-10); finding precision reported (K-11).
- Zero LLM calls on clean deals; LLM spend logged per contract.
- Every extracted field carries a source snippet that is verified against the text.
- Approval routing matches the answer key for 100% of test quotes, in Python and in the Salesforce Flow.
- A one-page "how to size the value" note (in DD-013): deals per quarter × error rate × cost per correction, plus hours saved per month-end close.

## Acceptance criteria
- [x] Scope, out of scope and stakeholders agreed
- [x] DEC-01 to DEC-58 decided and recorded here (MVP); DEC-59 to DEC-62 added for DD-010; DEC-63 to DEC-66 for DD-011; DEC-67 to DEC-72 for DD-009; DEC-73 to DEC-77 for DD-012; DEC-78 to DEC-83 for DD-016
- [x] RACI reviewed and agreed by the owner (Finance books and owns the booking; Deal Desk clears)
- [x] To-be process map reviewed by the owner; it matches the DD-005 Flows (parallel approvals, no placeholder check, separate Review and Blocked, Finance books) and the DD-008 outcomes
- [x] Glossary terms link to DD-002, with no second definition anywhere else
- [x] Data protection note reviewed (30-day LLM log retention agreed for now)
- [x] Definition of done agreed and copied into the PR template checklist
- [x] Repo `deal-desk-check` created on GitHub with this card as `docs/cards/DD-001_scope.md`
- [x] GitHub Project board created with one issue per card (`tools/github/setup_project.sh`)

**Proves:** "Has redesigned at least one commercial process end to end… mapped it, documented it" and "keep runbooks, process maps and the tool inventory up to date".
