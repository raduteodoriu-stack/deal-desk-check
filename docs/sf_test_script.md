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
| T-B1 | N-01 | Payment terms 45 | Deal Desk; Finance || PASS 2026-12-03, synthetic quote TB-01 (copy of QT-01 at 30-day terms; deleted after) |
| T-B2 | N-01 | Payment terms 75 | Deal Desk; CFO || PASS 2026-12-03, synthetic quote TB-02 (copy of QT-01 at 30-day terms; deleted after) |
| T-B3 | N-02 | Billing quarterly | Deal Desk; Finance || PASS 2026-12-03, synthetic quote TB-03 (copy of QT-01 at 30-day terms; deleted after) |
| T-B4 | N-03 | Term 48, end date moved to match | Deal Desk; CFO || PASS 2026-12-03, synthetic quote TB-04 (copy of QT-01 at 30-day terms; deleted after) |
| T-B5 | N-04 | 3-year quote (term 36): year 1 = platform 2,400 + 2,000 credits; years 2 and 3 = platform 12,000 + 10,000 credits each. Y1 ARR / ACV = 4,400 / 16,133 = 0.27, below the 0.60 floor. (With 10,000 year-1 credits the ratio is 0.66 and N-04 rightly doesn't fire.) | Deal Desk; CFO | PASS 2026-12-03, synthetic TB-05: Deal Desk; CFO (DD-004 agrees). The first shape (0.66) gave no approvers in both, as expected |
| T-B6 | N-05 | Uplift cap 3%, basis fixed | Deal Desk; Finance || PASS 2026-12-03, synthetic quote TB-06 (copy of QT-01 at 30-day terms; deleted after) |
| T-B7 | N-06 | Auto renewal off | Deal Desk || PASS 2026-12-03, synthetic quote TB-07 (copy of QT-01 at 30-day terms; deleted after) |
| T-B8 | N-07 | 24-month term, opt-out at month 12, notice 90 | Deal Desk; CFO; Legal || PASS 2026-12-03, synthetic quote TB-08 (copy of QT-01 at 30-day terms; deleted after) |
| T-B9 | N-07 not allowed | opt-out at month 6 | Blocking Rule = N-07; Submit stopped by `DD_Block_N07` || PASS 2026-12-03 on QT-03 (opt-out at month 6): Blocking Rule N-07; submit stopped with the N-07 message |
| T-B10 | N-08 | Rollover 20% | Deal Desk; Finance || PASS 2026-12-03, synthetic quote TB-10 (copy of QT-01 at 30-day terms; deleted after) |
| T-B11 | N-08 not allowed | Rollover 40% | Blocking Rule = N-08; Submit stopped || PASS 2026-12-03 on QT-02 (rollover 40%): Blocking Rule N-08; submit stopped |
| T-B12 | N-09 | MFN ticked | Deal Desk; Legal || PASS 2026-12-03, synthetic quote TB-12 (copy of QT-01 at 30-day terms; deleted after) |
| T-B13 | N-10 | Currency USD | Blocking Rule = N-10; Submit stopped || PASS 2026-12-03 on QT-08 (USD): Blocking Rule N-10; submit stopped |
| T-B14 | N-11 | Governing law France | Deal Desk; Legal || PASS 2026-12-03, synthetic quote TB-14 (copy of QT-01 at 30-day terms; deleted after) |
| T-B15 | N-12 | Start 120 days after the quote date (dates kept consistent) | Deal Desk || PASS 2026-12-03, synthetic quote TB-15 (copy of QT-01 at 30-day terms; deleted after) |
| T-B16 | N-13 | Bonus line of 1,000 credits on a 10,000-credit year (10%) | Deal Desk; Finance || PASS 2026-12-03, synthetic quote TB-16 (copy of QT-01 at 30-day terms; deleted after) |
| T-B17 | Q-01 | End date one day late | Blocking Rule = Q-01; Submit stopped || PASS 2026-12-03, synthetic TB-17: Blocking Rule Q-01; submit stopped with the Q-01 message |
| T-B18 | Q-08 | Move a non-verified account's quote to MoP Academic | Blocking Rule = Q-08; Submit stopped || PASS 2026-12-03 on QT-10: Blocking Rule Q-08; submit stopped |
| T-B19 | Q-10 | Expansion quote, credits only, no Amended Contract | Blocking Rule = Q-10; Submit stopped || PASS 2026-12-03 on QT-11: Blocking Rule Q-10; submit stopped |
| T-B20 | Worked example 1 | DD-002 worked example 1 (TCV ≥ 500,000 with non-standard terms) | Deal Desk; CFO; CRO (+ the N-rule roles) || PASS 2026-12-03, synthetic TB-20 (500,000 credits, Net 45): Deal Desk; Finance; CFO; CRO |

Approval flow (on T-B20):

| ID | Step | Expected | Result |
|---|---|---|---|
| T-B21 | Ada sets Status = Needs Review | One `Quote_Approval__c` per role, all Pending, created at the same second, each owned by its role's queue; quote In Review || PASS 2026-12-03, on QT-01 (not T-B20): approvals created per role, quote In Review |
| T-B22 | You open the Deal Desk and CRO records and use "Approve / Reject" → Approve | Quote still In Review (CFO Pending) || PASS 2026-12-03, QT-01: first approvals left the quote In Review |
| T-B23 | You approve CFO | Quote Approved; each record has Approver, Decided At, Business Days (weekdays minus national holidays) || PASS 2026-12-03, QT-01: quote Approved; Approver, Decided At set; Business Days 0 (same-day decision) |
| T-B24 | A-05: Ada changes a line quantity | All approvals Superseded; quote back to Draft || PASS 2026-12-03 after the fix (line Flows v3 save / v4 delete): on TB-01 In Review, a line quantity change superseded both approvals and set the quote to Draft; after resubmit and approval (quote Approved), deleting a line did the same. A date change also passes (Flow 2). First run failed before the fix |
| T-B25 | Resubmit, you reject one role without a comment, then with one | First stopped (comment required); then quote Rejected || PASS 2026-12-03: without comment stopped with "The decision was not saved: Say why you reject: the comment is required." (DEC-51); with comment quote Rejected |
| T-B26 | A-06: add Ada to the Deal Desk Approvals queue for this test; she uses Approve / Reject on her own quote's Deal Desk record | Error "A-06: you own this quote…"; record stays Pending. Remove her from the queue after || PASS 2026-12-03, run with You as quote owner (not Ada in the queue): A-06 error, record stayed Pending |
| T-B26b | Ada (not in any queue) opens an approval and uses Approve / Reject | "Only members of the … queue can decide this" || PASS 2026-12-04 (after DD_Approval_Decide v6 with the access override on): as Ada, Approve / Reject shows on QA-00017 and says only Deal Desk Approvals queue members can decide; record stays Pending. Admin still sees and opens Approve / Reject on QA-00016 (access through the DD_ permission sets). TB-02, TB-04, TB-12 deleted after |
| T-B26c | Ada edits Status on a Quote Approval directly | Not possible: the field is read-only for her || PASS 2026-12-04: Status is read-only for Ada on QA-00017 |
| T-B27 | A-07: set ExpirationDate in the past, then submit; separately, expire a quote that is In Review and try to approve | Submit stopped ("A-07: this quote has expired"); decision stopped by Flow 7 || PASS: submit with past ExpirationDate stopped (A-07, 2026-12-03); on TB-02 (expired 2026-12-01, In Review) Approve / Reject showed the A-07 screen and QA-00013 stayed Pending (2026-12-04) |
| T-B28 | A-08 holidays: as admin, set `Submitted_At__c` on one Pending approval to Friday 2026-10-09 09:00 (inline edit as System Administrator), then approve it with Approve / Reject | `Business_Days__c` = weekdays from 10 Oct 2026 to today minus the weekday holidays in between (12 Oct 2026 and, once passed, 8 Dec 2026). Example: decided on Tuesday 1 Dec 2026 gives 37 weekdays − 1 holiday = 36 || PASS 2026-12-04 on TB-04: QA-00015 submitted 2026-10-09 09:00, approved 4 Dec → Business Days 39 (40 weekdays − the 12 Oct holiday) |

## A. Booking gate

| ID | Step | Expected | Result |
|---|---|---|---|
| T-A1 | After `tools/sf/import_checks.md` | 15 checks, all latest; DL-01 to DL-03 Ready to Book; DL-12, DL-14, DL-15 Review; the rest Blocked || PASS 2026-12-03: 15/15 checks match the answer keys |
| T-A2 | Re-run both upserts | Same counts, no new records || PASS 2026-12-03: rerun idempotent, no new records |
| T-A3 | As You, set DL-08 Booking Status = Booked | Stopped by `DD_Booked_Needs_Passed_Check` || PASS 2026-12-03: stopped with the DD_Booked_Needs_Passed_Check message |
| T-A4 | As Ada, clear DL-12's check | Stopped (no Clear Contract Check permission) | PASS 2026-12-04: as Ada (login as), CC-00012 shows the Clearance fields read-only with no edit option (DD_AE has read only on Contract Check) |
| T-A5 | As You, clear DL-12 with code `other` and no text | Stopped (`DD_Clear_Other_Needs_Text`) || PASS 2026-12-03: stopped ("Reason code 'other' needs a written reason."). DL-12 moved to Ada for T-A5 to T-A7 (the loader leaves DL deals owned by You, so DD_Clear_Not_Opp_Owner stopped the first try, also correct), restored after |
| T-A6 | As You, clear DL-12 with `approved_post_signature`, reason "Legal confirmed the liability clause", Cleared By = you, Cleared At = now | Saved; Opportunity Latest Check Cleared ticked, Booking Status Ready to Book || PASS 2026-12-03: saved; Opportunity Latest Check Cleared = true, Booking Status Ready to Book |
| T-A7 | As You, set DL-12 Booked with Booking Date | Saved; field history shows who and when || PASS 2026-12-03: saved; Opportunity and Contract Check history show who and when. Restored to Review after |
| T-A8 | Second run for DL-08: edit DD-008's input so DL-08 passes, run with `--run-id R002`, upsert | `DL-08-R002` latest, `R001` unticked, Booking Status Ready to Book || PASS 2026-12-03: corrected copy of DL-08 (Net 30) run as R002 = PASS; R002 latest, R001 unticked, Ready to Book. R002 deleted and DL-08 restored after |
| T-A9 | Remove your DD Finance permission set; try to book DL-01 | Stopped (no Book Deal permission). Re-assign after | PASS 2026-12-04: without DD Finance, setting DL-01 to Booked was refused; with DD Finance it saved (then set back to Ready to Book) |
| T-A10 | DL-15 (C-21 injection case) | Security Flag ticked on its check; no other check flagged || PASS 2026-12-03: only DL-15 has Security Flag |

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
| T-D6 | Flow 6 | Set QT-15's opportunity to Closed Won | `Booking_Status__c = Checking` | PASS 2026-12-03 (restored after) |
| T-D7 | Field history | Metadata and history rows | Booking Status, Booking Date and the latest-check fields on Opportunity; the four clearance fields on Contract Check | PASS 2026-12-03: tracked in source and history rows written in T-A6 / T-A7 |

Known limit (DEC-53, post-MVP card DD-015): setting an In Review quote back to Draft by hand leaves its approvals Pending in the queues. Flow 7 refuses a decision on them (the quote isn't In Review), so nothing is wrongly approved; recall is an improvement after the MVP.

## E. DD-010 booking queue, actions, log and export

Run after `salesforce/README.md` section 7. You play Deal Desk and Finance (both permission sets); Ada is the AE.
Book only the deals named here, so the export example stays small. DL-12 was booked on 2026-12-06 in T-A7, before Flows 8 and 9 existed, so it has no Booked By and no Booking Event; it is kept as it is (a booking from before DD-010) and counts in the December export.

| ID | Area | Step | Expected | Result |
|---|---|---|---|---|
| T-E1 | Reason (DEC-60) | Re-import the checks with Summary; open DL-08 and DL-01 | DL-08 Latest Check Reason = "C-11 payment terms days: expected 30, found 60"; DL-01 empty || PASS 2026-12-07: DL-08 shows the C-11 line; PASS deals empty |
| T-E2 | Queue fields | After the backfill and ARR load, open DL-01 | Queue Entered At = the first check's run time (2026-12-01 23:42 UTC on dd-dev); Days in Queue filled; ARR Y1 146,000, Y2 193,500, Y3 231,000, Y4 blank || PASS 2026-12-07: Queue Entered At 2026-12-01 23:42 UTC (corrected after the first backfill took the rerun time); DL-01 Y1 146,000 / Y2 193,500 / Y3 231,000 |
| T-E3 | List view (DEC-59) | Opportunities → "Booking queue" | 14 DL deals (DL-12 is already Booked from T-A7): 3 Ready to Book (next owner Finance), 9 Blocked and 2 Review (Deal Desk); reason column filled for the 11 || PASS 2026-12-07 (Radu) |
| T-E4 | Report | Run "Booking queue by status" | Grand total Booked ARR = Σ of the 14 DL deals in the queue; chart by status; Oldest (days) per status || PASS 2026-12-07 (Radu) |
| T-E5 | Who can act | Log in as Ada (Login As) → DL-08 | Neither Book deal nor Send back to AE works for her (not visible, or the Flow refuses to run) || PASS 2026-12-07 (Radu, as Ada) |
| T-E6 | Send back (DEC-61) | As yourself: DL-08 → Send back to AE → `contract_correction_needed`, note "Net 60 in signed copy" | Status Sent Back, next owner AE; Ada has a Task due in 2 days; one Booking Event Blocked → Sent Back with code and note || PASS 2026-12-07: BE-00001 Blocked → Sent Back, contract_correction_needed, ARR 56,380; Task for Ada |
| T-E7 | Send back rules | DL-09 → Send back with `other` and no note | The screen asks for a note; nothing saved || PASS 2026-12-07: nothing saved |
| T-E8 | Book only when ready | DL-08 (Sent Back) → Book deal | "Only a deal that is Ready to Book can be booked"; nothing saved || PASS 2026-12-07 |
| T-E9 | Clearance logged | DL-08: clear its check R001 with `customer_amendment_pending` and a reason (as in T-A6) | Status Ready to Book; Booking Event Sent Back → Ready to Book with reason code `customer_amendment_pending` || PASS 2026-12-07: BE-00002 Sent Back → Ready to Book, customer_amendment_pending |
| T-E10 | Book (DEC-61) | DL-01 → Book deal → Next without choosing Yes, then with it | Without: "Complete this field"; with: Booked, Booking Date today, Booked By you; Booking Event Ready to Book → Booked with ARR 146,000 || PASS 2026-12-07 after one fix: the first version's checkbox didn't register the tick, so it became a required Yes choice (Flow 10 v2). BE-00003, DL-01 Booked by Radu |
| T-E11 | Gate still holds | `sf data update record --sobject Opportunity --where "Deal_Id__c='DL-04'" --values "Booking_Status__c=Booked"` | Refused by `DD_Booked_Needs_Passed_Check` (Blocked, not Ready to Book) || PASS 2026-12-07: refused with the gate message ("…Closed Won and Ready to Book…") |
| T-E12 | Stamp outside the action | Book DL-02, DL-03 and DL-08 (Ready to Book after T-E9) with `sf data update record` | Booked; Booking Date and Booked By stamped by Flow 8; three Booking Events || PASS 2026-12-07: DL-02, DL-03, DL-08 Booked, stamped; BE-00004 to BE-00006 |
| T-E13 | Log is read-only | As Ada, open a Booking Event | No Edit or Delete || PASS 2026-12-07 (Radu) |
| T-E14 | Export (DEC-62) | `python tools/sf/booking_export.py --period <this month>` | 5 rows (DL-12, booked on 2026-12-06 in T-A7, plus DL-01, DL-02, DL-03, DL-08); report RECONCILED: Σ Booked ARR €310,232.00 in Salesforce, file and engine; schedules match || PASS 2026-12-07: 5 rows, Σ Booked ARR €310,232.00 and Σ TCV €851,144.00 equal in Salesforce, file and engine (`reports/booking_recon_2026-12.md`); 2027-01 empty month reconciles too |

