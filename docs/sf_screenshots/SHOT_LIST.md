# Salesforce slice: screenshot shot list (DD-013, DEC-55)

Eight screenshots that show the DD-005 slice working. The README links to these file names, so save each PNG in this folder (`docs/sf_screenshots/`) with the exact name given.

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

Take the shots in this order, because shots 2–3 and 6–8 build on each other.

| # | File name | Record | User | Proves |
|---|---|---|---|---|
| 1 | `01_quote_routing_preview.png` | QT-09 | You or Ada | Routing preview (Flow `DD_Route_Quote`: N-rules plus A-02 to A-04) |
| 2 | `02_approvals_per_role.png` | QT-09 → Quote Approvals | Ada submits; You capture | One approval per role, owned by its queue, all in parallel |
| 3 | `03_reject_needs_comment.png` | A QT-09 Quote Approval | You | Approve / Reject screen Flow; reject comment rule (DEC-51) |
| 4 | `04_contract_check_block.png` | CC-00008 (DL-08) | You | BLOCK with findings: expected vs found, with contract evidence |
| 5 | `05_booking_refused.png` | Opportunity DL-08 | You | Booking gate validation rule `DD_Booked_Needs_Passed_Check` |
| 6 | `06_clearance_with_reason.png` | CC-00012 (DL-12) | You | A named person clears a REVIEW with a reason code and text |
| 7 | `07_booked_as_finance.png` | Opportunity DL-12 | You (DD Finance) | Booking allowed after clearance; field history shows who and when |
| 8 | `08_ada_read_only.png` | CC-00012 (DL-12) | Ada | The AE can see the check but can't edit or clear it |

## 1. `01_quote_routing_preview.png`: quote routing preview
- **Record:** quote QT-09 Q-2027-0209 v1.
- **User:** You (or Ada; the view is the same).
- **Click path:** App Launcher → **Quotes** → **All Quotes** → open **QT-09 Q-2027-0209 v1** → **Details** tab.
- **Must be visible:**
  - the quote name;
  - Status = Draft;
  - **Required Approvers** = `Deal Desk;Finance;CFO;CRO`;
  - **Blocking Rule** empty;
  - Term, Payment Terms, and the TCV / discount fields that drive the routing;
  - if they fit, the quote line items in the Related tab or below the details.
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

## 3. `03_reject_needs_comment.png`: the Approve / Reject screen stops a reject without a reason
- **Record:** the **Deal Desk** Quote Approval from shot 2.
- **User:** You.
- **Click path:**
  1. Open the Deal Desk approval → **Approve / Reject** (action button on the record).
  2. Choose **Reject** and leave the comment empty.
  3. Click **Next / Finish**.
- **Must be visible:** the error screen with the text "The decision was not saved: Say why you reject: the comment is required." The record stays Pending.
- **Alternative (A-06):** a self-approval error ("A-06: you own this quote, so you can't approve or reject it…") also works. That needs a quote you own (see T-B26 in [sf_test_script.md](../sf_test_script.md)), so the reject comment is the easier one.
- **After the shot (clean-up):**
  - Approve all four QT-09 approvals with Approve / Reject → **Approve**, so the quote ends as **Approved** and no Pending approvals are left in the queues.
  - This doesn't affect parity, which compares approvers and blocking rules, not Status.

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

## After all eight
- **Optional:** put DL-12 back to its test state, as after T-A7:
  1. Set Booking Status = Review and blank the Booking Date on the opportunity.
  2. Blank the four clearance fields on CC-00012.
- If you leave it booked, the 15 checks still match their answer keys. Only DL-12's Booking Status differs from T-A1.
- Tell me when the PNGs are in this folder. I'll check that the names match the README and tick the DD-013 screenshot box.
