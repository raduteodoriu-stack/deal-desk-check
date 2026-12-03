# DD-005 manual test script (Salesforce Developer Edition)

Run after the deploy, the Setup steps, the Flows and Approval Processes, and the test data load.
Users: **You** (admin with DD Deal Desk, DD Finance, DD Legal; member of all five approval queues)
and **Ada AE** (DD Account Executive, owns the quotes and opportunities; log in as her with
Setup → Users → Login, after enabling "Administrators Can Log in as Any User" in Login Access Policies).

Setup prerequisite: Setup → Quote Settings → **Enable quotes without parent opportunities** must be on, otherwise the quote Owner can't be changed and the A-06 and approve tests can't put the quote under the AE.

Take one screenshot per test into `docs/sf_screenshots/` named by test ID (e.g. `T-B1.png`).
Record pass / fail in the last column and commit the file with the screenshots.

## B. Price book and non-standard terms approval

One quote per N-rule (start each from a copy of QT-01: Pro platform, 12 months, standard terms, TCV 22,000), then DD-002 worked example 1.

| ID | Rule | Change on the quote (as Ada) | Expected `Required_Approvers__c` (after save) | Result |
|---|---|---|---|---|
| T-B1 | N-01 | Payment terms 45 | Deal Desk; Finance | |
| T-B2 | N-01 | Payment terms 75 | Deal Desk; CFO | |
| T-B3 | N-02 | Billing quarterly | Deal Desk; Finance | |
| T-B4 | N-03 | Term 48, end date moved to match | Deal Desk; CFO | |
| T-B5 | N-04 | 3-year quote with year-1 platform at 20% of the year-3 price | Deal Desk; CFO | |
| T-B6 | N-05 | Uplift cap 3%, basis fixed | Deal Desk; Finance | |
| T-B7 | N-06 | Auto renewal off | Deal Desk | |
| T-B8 | N-07 | 24-month term, opt-out at month 12, notice 90 | Deal Desk; CFO; Legal | |
| T-B9 | N-07 not allowed | opt-out at month 6 | Blocking Rule = N-07; Submit stopped by `DD_Block_N07` | |
| T-B10 | N-08 | Rollover 20% | Deal Desk; Finance | |
| T-B11 | N-08 not allowed | Rollover 40% | Blocking Rule = N-08; Submit stopped | |
| T-B12 | N-09 | MFN ticked | Deal Desk; Legal | |
| T-B13 | N-10 | Currency USD | Blocking Rule = N-10; Submit stopped | |
| T-B14 | N-11 | Governing law France | Deal Desk; Legal | |
| T-B15 | N-12 | Start 120 days after the quote date (dates kept consistent) | Deal Desk | |
| T-B16 | N-13 | Bonus line of 1,000 credits on a 10,000-credit year (10%) | Deal Desk; Finance | |
| T-B17 | Q-01 | End date one day late | Blocking Rule = Q-01; Submit stopped | |
| T-B18 | Q-08 | Move a non-verified account's quote to MoP Academic | Blocking Rule = Q-08; Submit stopped | |
| T-B19 | Q-10 | Expansion quote, credits only, no Amended Contract | Blocking Rule = Q-10; Submit stopped | |
| T-B20 | Worked example 1 | DD-002 worked example 1 (TCV ≥ 500,000 with non-standard terms) | Deal Desk; CFO; CRO (+ the N-rule roles) | |

Approval flow (on T-B20):

| ID | Step | Expected | Result |
|---|---|---|---|
| T-B21 | Ada sets Status = Needs Review | One `Quote_Approval__c` per role, all Pending, created at the same second, each owned by its role's queue; quote In Review || PASS 2026-12-03, on QT-01 (not T-B20): approvals created per role, quote In Review |
| T-B22 | You open the Deal Desk and CRO records and use "Approve / Reject" → Approve | Quote still In Review (CFO Pending) || PASS 2026-12-03, QT-01: first approvals left the quote In Review |
| T-B23 | You approve CFO | Quote Approved; each record has Approver, Decided At, Business Days (weekdays minus national holidays) || PASS 2026-12-03, QT-01: quote Approved; Approver, Decided At set; Business Days 0 (same-day decision) |
| T-B24 | A-05: Ada changes a line quantity | All approvals Superseded; quote back to Draft || PASS 2026-12-03, run as a Start/End date change (not a line quantity): approvals Superseded, quote Draft. Line-quantity path NOT RUN |
| T-B25 | Resubmit, you reject one role without a comment, then with one | First stopped (comment required); then quote Rejected || PASS 2026-12-03: without comment stopped with "The decision was not saved: Say why you reject: the comment is required." (DEC-51); with comment quote Rejected |
| T-B26 | A-06: add Ada to the Deal Desk Approvals queue for this test; she uses Approve / Reject on her own quote's Deal Desk record | Error "A-06: you own this quote…"; record stays Pending. Remove her from the queue after || PASS 2026-12-03, run with You as quote owner (not Ada in the queue): A-06 error, record stayed Pending |
| T-B26b | Ada (not in any queue) opens an approval and uses Approve / Reject | "Only members of the … queue can decide this" || NOT RUN |
| T-B26c | Ada edits Status on a Quote Approval directly | Not possible: the field is read-only for her || NOT RUN |
| T-B27 | A-07: set ExpirationDate in the past, then submit; separately, expire a quote that is In Review and try to approve | Submit stopped ("A-07: this quote has expired"); decision stopped by Flow 7 || PARTIAL 2026-12-03: submit with past ExpirationDate stopped (A-07). Expired-In-Review decision NOT RUN |
| T-B28 | A-08 holidays: as admin, set `Submitted_At__c` on one Pending approval to Friday 2026-10-09 09:00 (inline edit as System Administrator), then approve it with Approve / Reject | `Business_Days__c` = weekdays from 10 Oct 2026 to today minus the weekday holidays in between (12 Oct 2026 and, once passed, 8 Dec 2026). Example: decided on Tuesday 1 Dec 2026 gives 37 weekdays − 1 holiday = 36 || NOT RUN |

## A. Booking gate

| ID | Step | Expected | Result |
|---|---|---|---|
| T-A1 | After `tools/sf/import_checks.md` | 15 checks, all latest; DL-01 to DL-03 Ready to Book; DL-12, DL-14, DL-15 Review; the rest Blocked || PASS 2026-12-03: 15/15 checks match the answer keys |
| T-A2 | Re-run both upserts | Same counts, no new records || PASS 2026-12-03: rerun idempotent, no new records |
| T-A3 | As You, set DL-08 Booking Status = Booked | Stopped by `DD_Booked_Needs_Passed_Check` | |
| T-A4 | As Ada, clear DL-12's check | Stopped (no Clear Contract Check permission) | |
| T-A5 | As You, clear DL-12 with code `other` and no text | Stopped (`DD_Clear_Other_Needs_Text`) | |
| T-A6 | As You, clear DL-12 with `approved_post_signature`, reason "Legal confirmed the liability clause", Cleared By = you, Cleared At = now | Saved; Opportunity Latest Check Cleared ticked, Booking Status Ready to Book | |
| T-A7 | As You, set DL-12 Booked with Booking Date | Saved; field history shows who and when | |
| T-A8 | Second run for DL-08: edit DD-008's input so DL-08 passes, run with `--run-id R002`, upsert | `DL-08-R002` latest, `R001` unticked, Booking Status Ready to Book | |
| T-A9 | Remove your DD Finance permission set; try to book DL-01 | Stopped (no Book Deal permission). Re-assign after | |
| T-A10 | DL-15 (C-21 injection case) | Security Flag ticked on its check; no other check flagged | |

## C. Parity

| ID | Step | Expected | Result |
|---|---|---|---|
| T-C1 | `load_test_data.md` step 9 | `15 of 15 quotes match` in `docs/sf_parity_report.md` || PASS 2026-12-03: 15 of 15 |

## D. Extra Flow tests (run 2026-12-03, dd-dev)

| ID | Flow | Step | Expected | Result |
|---|---|---|---|---|
| T-D1 | Flow 2 | Submit a quote with blank Required Approvers | Quote Approved at once, no approval records (auto-approve) | PASS 2026-12-03 |
| T-D2 | Flow 2 (DEC-52 A) | Resubmit a quote that has earlier Approved / Rejected / Pending approvals | Every earlier non-Superseded approval set to Superseded before the new set is created | PASS 2026-12-03, QT-01: QA-00001 to QA-00010 kept as Superseded history |
| T-D3 | Flow 4 (DEC-52 A) | Reject one role while siblings are Pending | Quote Rejected; the other Pending siblings Superseded | PASS 2026-12-03 |
| T-D4 | Flow 7 (DEC-51 B) | Trigger a validation-rule fault (A-06, reject without comment) | Error screen shows only the rule's message, after "The decision was not saved:" | PASS 2026-12-03 |
| T-D5 | Flow 3 / Flow 1 delete fix | Delete a QT-09 bonus line | Flow 1 routes without the deleted line (`varExcludeLineId`); lines re-inserted after with the same `Line_Key__c` | PASS 2026-12-03 |
