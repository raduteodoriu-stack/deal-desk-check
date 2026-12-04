# Salesforce slice: screenshot shot list (DD-013, DEC-55)

Twelve screenshots: nine record pages that show the DD-005 slice working (01–08 plus 03b), and three Flow Builder canvases that show how it is built (09–11). 09b is optional. The README links to these file names, so save each PNG in this folder (`docs/sf_screenshots/`) with the exact name given.

**Users**
- **You**: the System Administrator, with the DD Deal Desk, DD Finance and DD Legal permission sets, and a member of all five approval queues.
- **Ada**: Ada AE, with the DD Account Executive permission set. She owns all 15 QT quotes and all 30 opportunities. To act as her, go to Setup → Users → Ada AE → **Login**, and use **Log out** at the top of the page to return.

**Org state when this list was written (queried from dd-dev):**
- There are no Pending approvals.
- QT-09 is Draft with Required Approvers set to Deal Desk; Finance; CFO; CRO.
- CC-00008 (DL-08) is BLOCK on C-11.
- CC-00012 (DL-12) is REVIEW on C-17 and has not been cleared.

**Before you capture**
- Use Lightning Experience in a browser window about 1400 px wide.
- Crop each screenshot to the record, with no bookmarks bar or other tabs visible.
- Every record is synthetic, so you don't need to blur anything.
- The org domain in the address bar is fine to show, but you can crop it out.

Take the shots in this order, because shots 2 → 3 → 3b and 6 → 7 → 8 build on each other. You can take shots 9–11 at any time.

| # | File name | Record | User | Proves |
|---|---|---|---|---|
| 1 | `01_quote_routing_preview.png` | QT-09 | You or Ada | Routing preview (Flow `DD_Route_Quote`: N-rules plus A-02 to A-04) |
| 2 | `02_approvals_per_role.png` | QT-09 → Quote Approvals | Ada submits; You capture | One approval per role, owned by its queue, all in parallel |
| 3 | `03_approvals_decided_sla.png` | QT-09 → Quote Approvals | You | Every decision has a named approver and a time, measured in business days against its target (A-08, K-02) |
| 3b | `03b_reapproval_on_change.png` | QT-09 → Quote Approvals | Ada changes; You capture | A change after approval supersedes every approval and sends the quote back to Draft (A-05) |
| 4 | `04_contract_check_block.png` | CC-00008 (DL-08) | You | BLOCK with findings: expected vs found, with contract evidence |
| 5 | `05_booking_refused.png` | Opportunity DL-08 | You | Booking gate validation rule `DD_Booked_Needs_Passed_Check` |
| 6 | `06_clearance_with_reason.png` | CC-00012 (DL-12) | You | A named person clears a REVIEW with a reason code and text |
| 7 | `07_booked_as_finance.png` | Opportunity DL-12 | You (DD Finance) | Booking allowed after clearance; field history shows who and when |
| 8 | `08_ada_read_only.png` | CC-00012 (DL-12) | Ada | The AE can see the check but can't edit or clear it |
| 9 | `09_flow_route_quote.png` | Flow DD_Route_Quote (Flow 1) | You | Routing logic: policy thresholds read from Custom Metadata, not hard-coded |
| 10 | `10_flow_quote_after_save.png` | Flow DD_Quote_After_Save (Flow 2) | You | Submit → supersede earlier approvals → one approval per role (A-05, A-07, DEC-52) |
| 11 | `11_flow_approval_decide.png` | Flow DD_Approval_Decide (Flow 7) | You | Queue membership, expiry and open checks before any decision is saved (A-06, A-07, A-08) |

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

## 4. `04_contract_check_block.png`: Contract Check with BLOCK and its findings
- **Record:** Contract Check **CC-00008** (opportunity DL-08).
- **User:** You.
- **Click path:** App Launcher → **Contract Checks** → **All** → open **CC-00008** → **Details** tab, then the **Related** tab → **Contract Check Findings**.
- **Must be visible:**
  - Outcome = **BLOCK**;
  - Failed Rules = `C-11`;
  - Rules Version;
  - Is Latest ticked;
  - Is Cleared unticked;
  - the finding row with Rule, Severity, Expected, Found and Evidence (the contract text).
- **Fit:** if the details and the finding don't fit one screen, use the finding's own record page instead, and make sure Expected / Found / Evidence are readable.
- **Why:** the check says what the contract says, what the quote says, and where in the contract, so a person can act without opening the PDF.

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
  3. Then **Related** tab → **Opportunity Field History**.
- **Must be visible:**
  - Booking Status = **Booked**;
  - Booking Date;
  - Latest Check Outcome = REVIEW with Latest Check Cleared ticked;
  - the history rows showing who changed Booking Status, and when.

## 8. `08_ada_read_only.png`: Ada's read-only view
- **Record:** Contract Check **CC-00012**.
- **User:** Ada.
- **Click path:** log in as Ada → open CC-00012 → **Details** tab.
- **Must be visible:**
  - the check and its clearance fields;
  - **no Edit button** and no pencil icons on the fields.
- **Why:** the AE who owns the deal can see why it is held, but can't clear it herself (separation of duties, T-A4).
- **Optional second crop:** QA-00017 as Ada, with Status read-only (T-B26c).

## Flow canvases (shots 9–11)
**For all three:**
- **User:** You.
- **Click path:**
  1. Setup → Quick Find "Flows" → **Flows**.
  2. Open the Flow name. That opens the active version; check that the version shown at the top is the Active one.
  3. Turn **Auto-Layout** on (toolbar toggle, top left of the canvas).
  4. Use **Zoom to fit**, then zoom in until the element labels are readable.
  5. Close the left Toolbox panel to gain width.
- **Must be visible:** the Flow name and Active status in the header, and element labels you can read without zooming the image.
- **Don't save anything.** If Flow Builder asks to save a new version when you leave, choose **Don't save**.

### 9. `09_flow_route_quote.png`: DD_Route_Quote (Flow 1)
- **Caption:** "Routes every quote on save: reads the thresholds from Custom Metadata, so changing the policy needs no Flow edit."
- **Fit:** this Flow has about 120 elements, so zoom to fit is unreadable. Take one zoomed crop of the section where the N-rules write Required Approvers:
  - the **Get Rule N_01_STD … N_13_B3** lookups, which read each N-rule threshold from Custom Metadata;
  - **Blocked?**;
  - **Set Outputs**;
  - **Update Quote Routed**, which writes `Required_Approvers__c`.
- **Note:** each N-rule test is a formula resource (`fxN01`, `fxN01Ap`, …), not a separate Decision box. That's why the canvas shows the lookups and the single assignment.
- **Optional second crop:** to show the N-rule logic itself, open the **Toolbox → Manager** tab, type `fxN0` in the search box and capture the list of formulas. Name it `09b_flow_route_quote_formulas.png`.

### 10. `10_flow_quote_after_save.png`: DD_Quote_After_Save (Flow 2)
- **Caption:** "On submit: stops expired quotes (A-07), supersedes earlier approvals (DEC-52), auto-approves when no one is needed, or creates one approval per role in its queue. A change to an approved quote sends it back to Draft (A-05)."
- **Must be visible:**
  - **What happened?** with its Submitted / Expired / Approved version changed paths;
  - **Supersede earlier approvals**;
  - **Any approvers?** → **Auto-approve**;
  - **Loop roles** → **Get queue** → **Build approval** → **Create approvals**.
- **Fit:** it has about 30 elements, so zoom to fit should work.

### 11. `11_flow_approval_decide.png`: DD_Approval_Decide (Flow 7)
- **Caption:** "The Approve / Reject screen: only queue members can decide (A-06), only while the quote is In Review and not expired (A-07); business days exclude Spanish holidays (A-08); a failed save shows the rule's message."
- **Must be visible:**
  - **Get approval** / **Get quote**;
  - **Still open?**, **Quote expired?** and **In the queue?**, with the **Not Open**, **A-07 expired** and **Not in queue** screens;
  - **Count holidays**;
  - the **Decide** screen → **Save decision**, and the **Error** fault path;
  - **Done**.
- **Fit:** zoom to fit should work.

## After all twelve
- **Optional:** put DL-12 back to its test state, as after T-A7:
  1. Set Booking Status = Review and blank the Booking Date on the opportunity.
  2. Blank the four clearance fields on CC-00012.
- If you leave it booked, the 15 checks still match their answer keys. Only DL-12's Booking Status differs from T-A1.
- Tell me when the PNGs are in this folder (nine record shots plus three Flow shots). I'll check that the names match the README and tick the DD-013 screenshot box.
