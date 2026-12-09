# Salesforce slice: screenshot shot list (DD-013, DEC-55)

Fourteen screenshots: ten record pages that show the DD-005 slice working (01–08 plus 02b and 03b), one Setup page that shows all eight Flows active (09), one dashboard page added with DD-010 (10), and the Superset page added with DD-011 (11; built outside Salesforce, spec in [../../reporting/superset/DASHBOARD.md](../../reporting/superset/DASHBOARD.md)), and the n8n workflow canvas added with DD-009 (12; built outside Salesforce, see [../../n8n/README.md](../../n8n/README.md)). How the Flows are built is shown by diagrams generated from the Flow source, in [../sf_flows.md](../sf_flows.md), not by Flow Builder canvas shots (DEC-58: the canvases are too large to capture readably). The README links to these file names, so save each PNG in this folder (`docs/sf_screenshots/`) with the exact name given.

**Users**
- **You**: the System Administrator, with the DD Deal Desk, DD Finance and DD Legal permission sets, and a member of all five approval queues.
- **Ada**: Ada AE, with the DD Account Executive permission set. She owns all 15 QT quotes and all 30 opportunities. To act as her, go to Setup → Users → Ada AE → **Login**, and use **Log out** at the top of the page to return.

**Org state when this list was written (queried from dd-dev):**
- There are no Pending approvals.
- QT-09 is Draft with Required Approvers set to Deal Desk; Finance; CFO; CRO.
- CC-00008 (DL-08) is BLOCK on C-11.
- CC-00012 (DL-12) is REVIEW on C-17 and has not been cleared.

**Org state after the shots:** QT-09 is Draft with four Superseded approvals (QA-00021 to QA-00024); DL-12 is Booked and CC-00012 is cleared; DL-08 is still Blocked.

**Before you capture**
- Use Lightning Experience in a browser window about 1400 px wide.
- Crop each screenshot to the record, with no bookmarks bar or other tabs visible.
- Every record is synthetic, so you don't need to blur anything.
- The org domain in the address bar is fine to show, but you can crop it out.

Take the shots in this order, because shots 2 → 2b → 3 → 3b and 6 → 7 → 8 build on each other. You can take shot 9 at any time.

| # | File name | Record | User | Proves |
|---|---|---|---|---|
| 1 | `01_quote_routing_preview.png` | QT-09 | You or Ada | Routing preview (Flow `DD_Route_Quote`: N-rules plus A-02 to A-04) |
| 2 | `02_approvals_per_role.png` | QT-09 → Quote Approvals | Ada submits; You capture | One approval per role, owned by its queue, all in parallel |
| 2b | `02b_approval_record.png` | QA-00021 (Deal Desk approval of QT-09) | You | What an approver sees: the rule that triggered the approval, the SLA target, the owning queue, and the actions |
| 3 | `03_approvals_decided_sla.png` | QT-09 → Quote Approvals | You | Every decision has a named approver and a time, measured in business days against its target (A-08, K-02) |
| 3b | `03b_reapproval_on_change.png` | QT-09 → Quote Approvals | Ada changes; You capture | A change after approval supersedes every approval and sends the quote back to Draft (A-05) |
| 4 | `04_contract_check_block.png` | CC-00008 (DL-08) | You | BLOCK with findings: expected vs found, with contract evidence |
| 5 | `05_booking_refused.png` | Opportunity DL-08 | You | Booking gate validation rule `DD_Booked_Needs_Passed_Check` |
| 6 | `06_clearance_with_reason.png` | CC-00012 (DL-12) | You | A named person clears a REVIEW with a reason code and text |
| 7 | `07_booked_as_finance.png` | Opportunity DL-12 | You (DD Finance) | Booking allowed after clearance; field history shows who and when |
| 8 | `08_ada_read_only.png` | CC-00012 (DL-12) | Ada | The AE can see the check but can't edit or clear it |
| 9 | `09_flows_active.png` | Setup → Flows | You | All eight `DD_` Flows are active in the org; their logic is in `docs/sf_flows.md` |
| 10 | `10_booking_queue_dashboard.png` | Dashboard "Booking queue" | You | Finance and Deal Desk see the ARR waiting to be booked and how old it is; chart, metric and table tie out (DD-010) |
| 11 | `11_superset_deal_desk_health.png` | Superset "Deal desk health" (localhost:8088) | You | A RevOps lead sees in five seconds turnaround, slow approver steps, first-check outcome mix, discount trend and the queue (DD-011) |
| 12 | `12_n8n_workflow.png` | n8n editor, workflow for DD-009 (localhost) | You | The contract check runs on a schedule with retries, a dry-run switch, explicit stops on a refused write, and no automatic booking (DD-009) |

## 1. `01_quote_routing_preview.png`: quote routing preview
- **Record:** quote QT-09 Q-2027-0209 v1.
- **User:** You (or Ada; the view is the same).
- **Click path:** App Launcher → **Quotes** → **All Quotes** → open **QT-09 Q-2027-0209 v1** → **Details** tab.
- **Must be visible:**
  - the quote name;
  - Status = Draft and Grand Total (€660,000) in **Quote Information** / **Totals**;
  - the **Deal Desk Routing** section: **Required Approvers** = `Deal Desk;Finance;CFO;CRO`, **Blocking Rule** empty, Segment, Approval Reasons;
  - the **Deal Terms** section: Term (months), Payment Terms (days), Start Date / End Date.
- **Fit:** collapse Prepared For, Address Information and System Information (click their headers) so Quote Information, Deal Desk Routing, Deal Terms and Totals fit on one screen.
- **Why:** the approvers are worked out on every save, before anyone submits. The AE can see who will need to approve before sending the quote. This is the same answer the DD-004 engine gives; see [sf_parity_report.md](../sf_parity_report.md), 15/15.

## 2. `02_approvals_per_role.png`: approvals created per role, in parallel
- **Record:** QT-09, then its Quote Approvals related list.
- **User:** Ada submits; You capture.
- **Click path:**
  1. Log in as Ada.
  2. Open QT-09 → **Edit** → set Status = **Needs Review** → **Save**.
  3. Log out back to You.
  4. Reopen QT-09 → **Related** tab → **Quote Approvals** → **View All**.
- **Must be visible:**
  - four records (Deal Desk, Finance, CFO, CRO), all **Pending**;
  - each owned by its queue (e.g. Deal Desk Approvals);
  - the same Submitted At on all four;
  - quote Status = **In Review** (use a second crop or the breadcrumb if it doesn't fit).
- **Why:** all approvers work in parallel, and the queue owns each record, so nobody waits for a named person (DEC-46).

## 2b. `02b_approval_record.png`: one approval, as the approver sees it
- **Record:** QA-00021, the Deal Desk approval of QT-09, still **Pending** (take it before shot 3).
- **User:** You.
- **Click path:** open https://orgfarm-409e948cf3-dev-ed.develop.lightning.force.com/lightning/r/Quote_Approval__c/a02gK00000X6hQfQAJ/view → **Details** tab.
- **Must be visible:**
  - the header actions **Approve / Reject**, **Change Owner**, **Sharing**;
  - Role Deal Desk, Status Pending;
  - **Rules** (N-13 bonus credits 8%; A-04: N-13, A-02, A-03 triggered);
  - Submitted At, **Target Business Days 1**;
  - Owner **Deal Desk Approvals** (the queue);
  - the Quote link.
- **Caption:** "What an approver sees: the rule that triggered the approval, the SLA target (1 business day), queue ownership, and the Approve / Reject / Change Owner / Sharing actions."
- **Why:** the approver doesn't have to open the quote to know why they were asked. The decided state (Approver, Decided At, Business Days) is shown in shot 3.

## 3. `03_approvals_decided_sla.png`: approvals decided, measured against their targets
- **Record:** QT-09, after shot 2 (four Pending approvals, quote In Review).
- **User:** You.
- **Click path:**
  1. Open QT-09 → **Related** tab → **Quote Approvals** → **View All**.
  2. Open each approval (Deal Desk, Finance, CFO, CRO) → **Approve / Reject** → **Approve**, with a short comment (e.g. "Within policy: TCV and bonus credits as quoted") → **Next / Finish**.
  3. Go back to the QT-09 Quote Approvals list (refresh it).
- **Must be visible:**
  - four records, Status **Approved**;
  - **Approver** (you) and **Decided At** on each;
  - **Business Days** next to **Target Business Days**: the targets are Deal Desk 1 and Finance / CFO / CRO 2. Business Days is 0 because you decide on the same day.
  - quote Status **Approved** (the breadcrumb, or a second crop of the quote's status path).
- **Why:** this is the A-08 approval SLA. Each step is timed in business days, Monday to Friday, with Spanish national holidays excluded. That timing feeds K-02 (approval cycle time: business hours per approver step, compared with the A-08 targets). The approver and the time are recorded on every decision.

## 3b. `03b_reapproval_on_change.png`: a change after approval needs re-approval
- **Record:** QT-09 line **QT-09-2** (Committed compute credits, year 1, quantity 300,000), then the QT-09 Quote Approvals list.
- **User:** Ada makes the change; You capture.
- **Click path:**
  1. Log in as Ada.
  2. Open QT-09 → **Related** tab → **Quote Line Items** → the row with quantity 300,000 and Contract Year 1 → **Edit** → Quantity **310,000** → **Save**.
  3. Log out back to You.
  4. Open QT-09 → **Related** tab → **Quote Approvals** → **View All**, then refresh.
- **Must be visible:**
  - the four approvals from shot 3, now **Superseded** (Approver and Decided At still filled, so the history is kept);
  - quote Status **Draft**.
- **Why:** A-05: an approval is valid only for the exact quote version approved. A change to price, quantity, term, dates or terms after approval cancels the approvals, so nobody can raise the volume on an approved quote and book it.
- **After the shot (clean-up):** as Ada, set the QT-09-2 quantity back to **300,000**. The quote stays Draft with Superseded approvals, which is the same state it was in before shot 2. Parity is not affected, because Required Approvers is recalculated on save.

## 4. `04_contract_check_block.png`: Contract Check with BLOCK and its finding
- **Record:** Contract Check **CC-00008** (opportunity DL-08), finding **CF-000011**.
- **User:** You.
- **Click path:** open CC-00008 → **Related** tab → **Findings** → **View All**.
- **Must be visible:**
  - the breadcrumb **Contract Checks > CC-00008**;
  - the finding row: Rule **C-11**, Severity **BLOCK**, Expected **30**, Found **60**;
  - **Evidence**: "p3: Payment is due within 60 days of the invoice date…" (page and the contract's own words).
- **Optional second crop:** the CC-00008 **Details** tab with Outcome BLOCK, Failed Rules C-11, Rules Version, Is Latest ticked and Is Cleared unticked. Alternatively, open CF-000011 itself: its page shows Rule, Severity, Expected, Found and the full **Contract Evidence** section.
- **Why:** C-11 checks that the payment terms in the signed contract equal the approved quote terms. The quote was approved at Net 30, but the contract says 60 days, so booking is blocked. The finding gives what was expected, what was found, and the page and words in the contract, so a person can act without opening the PDF.

## 5. `05_booking_refused.png`: booking refused before clearance
- **Record:** opportunity **DL-08**.
- **User:** You. You hold DD Finance, which proves that even Finance can't book a blocked deal.
- **Click path:** open opportunity DL-08 → edit **Booking Status** → choose **Booked** → **Save**.
- **Must be visible:**
  - the red error "Can't book: the latest contract check must be PASS or cleared by Deal Desk, the opportunity must be Closed Won, and you need the Book Deal permission (Finance).";
  - Latest Check Outcome = BLOCK on the page.
- **After the shot:** **Cancel**. Nothing is saved.

## 6. `06_clearance_with_reason.png`: clearance by a named person with a reason
- **Record:** Contract Check **CC-00012** (DL-12, REVIEW on C-17).
- **User:** You.
- **Click path:** open CC-00012 → **Edit** → fill the four Clearance fields and **Save**:
  - **Clear Reason Code** = `approved_post_signature`;
  - **Clear Reason** = "Legal confirmed the liability clause";
  - **Cleared By** = You;
  - **Cleared At** = now.
- **Must be visible (after Save):**
  - Outcome = REVIEW;
  - the four clearance fields filled;
  - **Is Cleared** ticked.
- **Why:** nothing clears itself. A named person with the Clear Contract Check permission gives a coded reason, and field history logs it.

## 7. `07_booked_as_finance.png`: booking allowed as Finance
- **Record:** opportunity **DL-12**.
- **User:** You (with DD Finance).
- **Click path:**
  1. Open DL-12 and check that Booking Status = **Ready to Book** and Latest Check Cleared is ticked.
  2. **Edit** → Booking Status = **Booked**, Booking Date = today → **Save**.
  3. Scroll the right-hand column to **Opportunity Field History** (below Contract Checks), so it sits next to the Booking section.
- **Must be visible:**
  - Booking Status = **Booked**;
  - Booking Date;
  - Latest Check Outcome = REVIEW with Latest Check Cleared ticked;
  - in the right-hand column, **Opportunity Field History**: Review → Ready to Book (the clearance) and Ready to Book → Booked, each with the user and the time. One screen, no second file.
- **Why:** the outcome stays REVIEW after clearance on purpose. The check records what was found in the contract; the clearance and the booking are separate facts with a name and a time, so the audit trail shows that the deal was booked with an accepted exception.

## 8. `08_ada_read_only.png`: Ada's read-only view
- **Record:** Contract Check **CC-00012**.
- **User:** Ada.
- **Click path:** log in as Ada → open CC-00012 → **Details** tab.
- **Must be visible:**
  - the check and its clearance fields;
  - **no Edit button** and no pencil icons on the fields.
- **Why:** the AE who owns the deal can see why it is held, but can't clear it herself (separation of duties, T-A4).
- **Optional second crop:** QA-00017 as Ada, with Status read-only (T-B26c).

## 9. `09_flows_active.png`: all eight Flows active
- **Caption:** "Setup → Flows in the Developer Edition org: the eight unmanaged `DD` Flows, all Active (seven autolaunched, one screen Flow). The two Managed-Installed rows below them ship with the org and are not part of this project." The same caption sits under the image in `docs/sf_flows.md`.
- **User:** You.
- **Click path:** Setup → Quick Find "Flows" → **Flows** → list view **All Flows**, sorted by **Package State** so the eight Unmanaged `DD` Flows come first.
- **Must be visible:**
  - the eight Flow labels: DD Route Quote, DD Quote After Save, DD Quote Line After Save, DD Quote Line After Delete, DD Quote Approval Decided, DD Contract Check Latest, DD Opportunity Closed Won, DD Approval Decide;
  - the **Process Type** column (seven Autolaunched, one Screen Flow);
  - the **Active** tick on every row.
- **Why:** it proves the Flows are live in the org, not only files in the repo. What each one does is in [../sf_flows.md](../sf_flows.md), generated from the same files by `tools/sf/flow_to_mermaid.py`.
- **Not taken:** Flow Builder canvas shots. `DD_Route_Quote` has 57 elements and 117 formulas, so a canvas that fits the screen can't be read (DEC-58).

## 10. `10_booking_queue_dashboard.png`: booking queue dashboard
- **Caption:** "Dashboard 'Booking queue' in the Developer Edition org: Booked ARR waiting to be booked, by booking status, with the number of deals and the oldest wait per status. All three widgets read the report 'Booking queue by status'."
- **User:** You.
- **Click path:** App Launcher → **Dashboards** → folder **DD Booking Dashboards** → **Booking queue**.
- **Must be visible:**
  - the bar chart of ARR waiting by booking status (Review €162K, Blocked €829K);
  - the metric **ARR waiting to book**: €990K;
  - the table by status with Sum of Booked ARR, Average Days in Queue, Record Count and Oldest (days).
- **Why:** Finance and Deal Desk see what is waiting to be booked and how old it is, and the three widgets tie out: €161,725 (Review, 2 deals) + €828,640 (Blocked, 8 deals) = €990,365.
- **Taken after DD-010:** 10 deals are waiting and 5 are Booked (DL-12, DL-01, DL-02, DL-03, DL-08), so there is no Ready to Book row. This shot is not part of the 2 → 3b and 6 → 8 sequences above.

## 12. `12_n8n_workflow.png`: n8n workflow
- **Caption:** "n8n workflow for DD-009. Every 15 minutes, or on demand with Run now, it finds Closed Won deals that are not Booked and have a contract version that has not been checked, runs the check, saves the check and its findings to Salesforce, and posts the result to Slack and email. A check that fails 3 times is parked as REVIEW. A dry-run switch (`DD_DRY_RUN`) writes nothing. The workflow stops explicitly if Salesforce refuses a write. Nothing is booked automatically."
- **User:** You.
- **Click path:** n8n at localhost → **Workflows** → the DD-009 contract check workflow → zoom to fit.
- **Must be visible:** both triggers (Every 15 minutes, Run now), Park as REVIEW, Dry run?, the two save steps, the two Stop nodes, and Slack + email at the end.
- **Why:** it shows the orchestration in one picture: the check runs without anyone starting it, failures don't get lost, and a person still books.

## After all fourteen
- **Optional:** put DL-12 back to its test state, as after T-A7:
  1. Set Booking Status = Review and blank the Booking Date on the opportunity.
  2. Blank the four clearance fields on CC-00012.
- If you leave it booked, the 15 checks still match their answer keys. Only DL-12's Booking Status differs from T-A1.
- All fourteen PNGs are in this folder and were checked against this list.
