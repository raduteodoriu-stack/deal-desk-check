# Test set (DD-003)

Hand-written expectations that exist before any code. Every later card is done only when it matches these keys. Rules version: **v1.4** (`rules/deal_desk_rules_v1.4.json`). All data is synthetic.

## Layout
| Path | What it is |
|---|---|
| `deals/DL-01/` … `DL-15/` | Full deals: `quote.json`, `opportunity.json`, `account.json`, `contract_spec.json` |
| `quotes/QT-01.json` … `QT-15.json` | Quote-only cases: `{case_id, rules_version, quote, account}` |
| `answer_keys.csv` | One row per deal: outcome, primary and derived rules, catching stage, approvers, ARR / ACV / TCV / concession |
| `quote_keys.csv` | One row per quote-only case: valid, blocking rule, warnings, approvers, segment, figures |
| `workings/DL-xx.md`, `QT-xx.md` | Hand workings: line arithmetic, ARR_y, ACV, TCV, concession, rule-by-rule routing, the planted error |
| `CHANGES.md` | Every change to a key after sign-off, with the reason |
| `SIGNOFF.md` | Owner sign-off per batch |

## Conventions
- **Money** is a string with 2 decimals (`"51000.00"`); quantities are numbers. Discounts are percent strings (`"15"`).
- **Discount** on a line is measured against the applicable list (price after the credit tier or the academic factor): net = applicable list × quantity × (1 − discount %). The approver and CPQ reference are recorded on the line (`discount_approved_by`, `cpq_approval_ref`); `"CPQ auto-approval"` means the discount sat in a no-approval band but is still recorded (Q-12).
- **Free months** sit on the line (`free_months`); `net_amount` stays the run-rate.
- **Bonus credits** are `CMP-CRED` lines with `bonus: true`, 100% discount, zero net, and `bonus_terms`.
- **Partial contract years** use a fractional quantity of the yearly unit (QT-06: platform year 2 = 0.5), so Q-11 holds without a special case; ARR_y is annualised × 12 ÷ months in that year.
- **`non_standard_terms`** on a quote holds every N-rule term, standard or not: `auto_renewal`, `non_renewal_notice_days`, `renewal_uplift {cap_pct, basis (fixed | cpi_plus), cpi_plus_pp, cycles (null = every renewal), applies_to}`, `opt_out {at_month, notice_days}` or null, `credit_rollover_pct`, `liability_cap_months`, `uncapped_liability`, `mfn`, `custom_sla_credits`, `custom_data_residency`, `governing_law`. Payment days, billing frequency, term and currency are top-level quote fields.
- **`approvals[]`** on deals: `{role, rules, status (Approved | Superseded), quote_version, approved_on}`. Quote-only cases have none yet.
- **`contract_spec.json`**: `slot_values` hold what the contract states **before** the planted error is applied (they match the quote). `planted_error` states the one change; `also_changes` lists other slots the same error moves (e.g. DL-04 end date, DL-06 order-form line). The DD-006 generator renders with and without it.
- **Clause variants**: `standard`, `absent` (optional clause not in the contract), or a playbook variant ID (`CL-OPT-01.v1`, `CL-CRD-01.rollover`, `CL-LAW-01.es/.pt/.fr`).

## Key formats
- `expected_failed_rules`: primary plus derived rules, `;`-separated, sorted.
- `expected_approvers`: `Role [rules]` in the fixed role order (Deal Desk, Finance, CFO, CRO, Legal), joined by ` | `; `none` when no deal desk approval is needed; `none (not routed)` for invalid quotes.
- `expected_warnings`: `rule:line_no`, `;`-separated.
- `expected_catching_stage`: `precheck_regex`, `precheck_missing_clause`, `precheck_diff_llm`, `precheck_page_sequence`, `precheck_injection`, or `none`.
- Figures for invalid quotes are empty: an invalid quote is not routed or booked (DEC-24 decision 3, option A).

## Synthetic identities
Organisation names contain "Ficticio / Fictício / Fictif" and are invented. VAT IDs follow each country's format and **fail** its checksum (ES CIF control digit/letter, PT NIF mod 11, FR VAT key = (12 + 3 × (SIREN mod 97)) mod 97). Emails use the reserved `.example` domain. Signatories are invented names.

## Coverage
- 3 clean deals (DL-01 and DL-02 are the DD-002 worked examples; DL-03 has approved Net 45 and a 4% cap) and 12 deals with one planted error each.
- 12 different C-rules as primary: C-03, C-05, C-08, C-09, C-11, C-13, C-14, C-15, C-17, C-18, C-20, C-21. Regex-stage catches: 6 (DL-04, 05, 06, 07, 08, 13). Diff → LLM: 3 (DL-10, 11, 12). Structure screens: missing clause (DL-09), page sequence (DL-14), injection (DL-15).
- Segments: 7 SMB / Mid-Market (Pro), 8 Enterprise.
- Quote-only: Q-rule blocks QT-10 (Q-08), QT-11 and QT-15 (Q-10); warnings only QT-12 (Q-11, Q-12); not allowed QT-02 (N-08), QT-03 (N-07), QT-08 (N-10); contract binding QT-13 and QT-14.
- No case tests price or discount approval (owned by CPQ).
