# Deal desk findings: three recommendations (DD-011)

**To:** Director of Revenue Operations · **From:** Deal Desk analytics · **Data:** `kpis.*` in Postgres, built by dbt (`reporting/`)

**Read this first.** January to November 2026 is a *generated* history (DEC-64 A). It has 198 quotes, and each one is a DD-003 test case with shifted dates. The DD-004 engine decided the routing, ARR and TCV, so those are real rule results. The *timing* (when approvers act, check outcomes, delays) is drawn from stated assumptions, and two patterns were planted on purpose (`tools/analytics/gen_history.py`). The point of this memo is to show that the dashboard finds patterns like these and turns them into decisions; the figures are not a claim about a real business. December 2026 is the Salesforce test set (15 deals, built to be error-heavy), and it reconciles to the cent: 5 booked deals, €310,232.00 Booked ARR, €851,144.00 TCV. All four legs agree: Salesforce, export, engine and dbt mart.

| KPI (DD-002 section 9) | Jan–Nov 2026 (history) |
|---|---|
| K-01 Quote turnaround (business hours, submission to final approval; 0 if none needed) | median 7.7 h, P90 39.8 h (149 approved quotes) |
| K-02 Approver steps within the A-08 target (Deal Desk 1 business day, others 2) | 77% (234 steps) |
| K-03 First-pass approval rate | 90% of submitted quotes (82% of those that needed an approver) |
| K-04 Non-standard deal rate (≥ 1 N-rule) | 44% |
| K-05 Weighted subscription discount (1 − Σ net ÷ Σ list, platform + support) | 12.7% |
| K-06 First contract check PASS | 61% (113 deals) |
| K-07 Booking accuracy (no correction within 90 days) | 96% (111 booked) |
| K-08 Days to book (Closed Won to booking date, rules v1.7) | median 4 days |

## 1. Keep the CFO's fixed approval slot and give Legal the same

From July the CFO decided in a fixed twice-weekly slot. The CFO step median fell from **26.5 to 10.6 business hours**, and steps within the 2-day target rose from **14% to 88%** (K-02). Quote turnaround P90 fell from **44.6 h to 31.5 h**, and the median from 9.7 h to 7.2 h (K-01). Legal is now the slowest step: median 16 to 20 business hours, only about **half of its steps within target**, and about 1 in 6 Legal steps ends in a rejection. Quotes that need Legal take a median of 22.6 h against 17.0 h for those that don't.

*Recommendation:* make the CFO slot standard, and set the same kind of slot for Legal, together with pre-approved fallback positions from the clause playbook (DD-006) for the N-rules that send most quotes to Legal.
*Moves:* K-02 (Legal within target from ~50% toward the CFO's 88%), K-01 P90.

## 2. Send the approved non-standard wording into the contract, not just the quote

Deals with a non-standard term fail the first contract check far more often. **27% BLOCK** against **6%** for standard deals, and only 48% PASS against 71% (K-06). A first-run BLOCK costs time: those deals take a median of **15 days to book** against **4 days** after a PASS (K-08). Of 17 send-backs, **11 were `contract_correction_needed`**: the signed paper didn't match what was approved.

*Recommendation:* when Deal Desk approves an N-rule exception, generate the matching clause text from the playbook and attach it to the quote, so Legal drafts from the approved wording instead of retyping it.
*Moves:* K-06 PASS share for non-standard deals, K-08 median, and fewer `contract_correction_needed` send-backs.

## 3. Watch booking corrections with a 90-day window, and add the missing path in Salesforce

K-07 is 96% in the history (4 corrections in 111 bookings). In Salesforce it is **100% by construction**: no path takes a deal out of Booked except an admin edit, which leaves no Booking Event, so a real correction would be invisible. Deals booked less than 90 days before the data ends are still inside their window (`k07_booking_accuracy.window_complete`).

*Recommendation:* add a Finance-only "Correct booking" action that logs a Booking Event (from Booked, with a reason code), and report K-07 only for complete 90-day windows.
*Moves:* K-07 becomes measurable on real data; Finance gets an audit trail for every post-booking change.

## What this memo does not claim
- The history's timings and both planted patterns are assumptions, so recommendations 1 and 2 show the method, not evidence. The volume mix is also inherited from the test set: 24% of generated quotes stop at a blocking Q- or N-rule because DD-003 was built error-heavy.
- K-09 to K-11 (extraction and check accuracy) are measured on the test set in `docs/test_report.md`, not here.
- Postgres stands in for Snowflake; the dbt models carry over unchanged in shape.
