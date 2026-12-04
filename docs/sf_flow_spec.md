# DD-005 C: Flow build spec

Build Flows 2 to 7 in Setup (DEC-44 A), in this order, then retrieve them (`salesforce/README.md` step 5).
Flow 1 is source in the repo (DEC-49 B): deploy it, then open it in Flow Builder to review; this section is its design.
Approvers decide with an Approve / Reject screen Flow, not classic Approval Processes (DEC-47 B): Salesforce's
Order of Execution says flows and custom validation rules don't run again after a workflow-style field update, so an
Approval Process field update could skip both the quote roll-up and the A-06 check. A normal save from a Flow runs everything.
Every threshold comes from `Deal_Desk_Rule__mdt` (generated from the rules JSON); no number is typed
into a Flow. Element names below are the API names to use, so the retrieved XML reads the same as this spec.

| # | Flow (API name) | Type | Card line it delivers |
|---|---|---|---|
| 1 | `DD_Route_Quote` | Autolaunched (subflow) | C: sets Applicable List, Required Approvers, Segment, Q-10 / N-13 blocks |
| 2 | `DD_Quote_After_Save` | Record-triggered, Quote, after save | C: runs 1 on every save (DEC-46 A preview); creates `Quote_Approval__c` on submit; B: A-05 |
| 3 | `DD_Quote_Line_After_Save` | Record-triggered, Quote Line Item, after save + after delete | C: runs 1 when lines change; B: A-05 |
| 4 | `DD_Quote_Approval_Decided` | Record-triggered, Quote Approval, after save | C: all approved → Approved, any rejected → Rejected |
| 5 | `DD_Contract_Check_Latest` | Record-triggered, Contract Check, after save | C: latest check, copy to Opportunity, Booking Status |
| 6 | `DD_Opportunity_Closed_Won` | Record-triggered, Opportunity, before save | C: Closed Won → Checking |
| 7 | `DD_Approval_Decide` | Screen Flow, launched by the "Approve / Reject" action on Quote Approval | B: one queue per role, parallel; A-06 (with the validation rule); A-07; A-08 business days (DEC-48 A) |

Why Flows here and not validation rules: routing needs the quote lines and the Custom Metadata bands,
and the latest-check copy needs child records; a validation rule can read neither. Why not Apex: an
admin can open and change every step in Flow Builder.

Conventions: "Get" = Get Records, "Assign" = Assignment, "Decide" = Decision, "Update" = Update Records.
Percent fields read in a Flow as the number shown (3 = 3%). Text variables for reasons hold one line per
rule, e.g. `N-01: Net 75`.

---

## Flow 1. `DD_Route_Quote` (autolaunched subflow)

**Input variables:** `recordId` (Text, available for input); `varExcludeLineId` (Text, available for input, blank except from the delete Flow). **Output variables:** `outDealDesk`, `outFinance`, `outCFO`, `outCRO`, `outLegal` (that role's reasons, `; `-separated; Flow 2 writes them to `Rules__c`). **Runs in:** system context without sharing.

**Source (DEC-49 B):** `salesforce/force-app/main/default/flows/DD_Route_Quote.flow-meta.xml`. The source mostly uses formula resources instead of one Decision per rule: each rule has `fx<rule>` (fires), `fx<rule>Ap` (approvers from its Custom Metadata record) and `fx<rule>Line` (reason); each role's reasons are `fxR<role>`. Percent fields are first copied into Number variables (`varUpliftPct`, `varRolloverPct`), so every comparison uses the number shown (3 = 3%).

### 1.1 Read the quote, its lines and the bands

| Element | Settings |
|---|---|
| Get `getQuote` | Quote where Id = `recordId`; first record; all fields |
| Get `getLines` | Quote Line Item where QuoteId = `recordId` and Id ≠ `varExcludeLineId`; all records; sort by `Contract_Year__c` ascending |
| Get `getRule_<NAME>` | One Get per Custom Metadata record used below, Deal Desk Rule where DeveloperName = `<NAME>` (A_02, A_03, A_04, N_01_STD, N_01_B1, N_01_B2, N_02_QUARTERLY, N_02_MONTHLY, N_03_MAX, N_03_STD, N_04, N_05_MIN_CAP, N_05_CYCLES, N_09, N_11, N_12, N_13_B1, N_13_B2, N_13_B3, P_06_T1..T3, P_12). Custom Metadata Gets don't count against query limits |

Variables: `varDealDesk`, `varFinance`, `varCFO`, `varCRO`, `varLegal` (Text, reasons per role);
`varNFired` (Boolean); `varBlock` (Text); `varPlatformSku` (Text); `varSegment` (Text);
`varTCV`, `varInvRecurring`, `varARR1`, `varPrevYearARR`, `varYearARR` (Currency); `varYear` (Number);
`varStepDown` (Boolean); `varCommitted`, `varBonus`, `varBonusPctMax` (Number).

### 1.2 Loop the lines once (`loopLines` over `getLines`)

Inside the loop, in order:

1. **Applicable list (P-06, P-12).** Decide on `Line_SKU__c`:
   - `CMP-CRED` and not `Bonus__c`: find the tier where `Quantity` (summed for that contract year, see note) ≥ `P_06_Tn.Lower__c` and (`Upper__c` blank or ≤ `Upper__c`); applicable = `ListPrice × (1 − P_06_Tn.Number_Value__c / 100)`. A bonus `CMP-CRED` line takes the tier of the year's committed credits counted so far.
   - Academic price book (`getQuote.Pricebook2.Is_Academic__c`) and the product is academic eligible in a `P_12.Text_Value__c` family: applicable = the price book entry price (already 0.60 × list).
   - Otherwise applicable = `ListPrice`.
   Add the line to a collection `colLinesToUpdate` with `Applicable_List__c` set **only if it changed** (avoids an endless save loop with Flow 3).
   *Note:* DD-003 has one CMP-CRED line per contract year, so the line's own quantity is the year's commit. If a quote ever splits a year's credits over two lines, tier on the year's sum (same as DD-004 `committed_credits_by_year`).
2. **Platform (Q-10).** If `Is_Base_Platform__c`: if `varPlatformSku` is blank set it to `Line_SKU__c`; else if it differs set `varPlatformSku = "MULTI"`.
3. **TCV / ACV.** `varTCV += Invoiced_Amount__c`; if `Line_Kind__c = "recurring"` then `varInvRecurring += Invoiced_Amount__c`.
4. **ARR by year (N-04).** If `Line_Kind__c = "recurring"`: when `Contract_Year__c ≠ varYear` (a new year starts): if `varYear > 0` and `varYearARR < varPrevYearARR` then `varStepDown = true`; then `varPrevYearARR = varYearARR` (only when `varYear > 0`), `varYearARR = 0`, `varYear = Contract_Year__c`. Then `varYearARR += Annual_Run_Rate__c`; if `Contract_Year__c = 1`, `varARR1 += Annual_Run_Rate__c`.
   (Lines are sorted by year, so one pass compares each year with the one before.)
5. **Bonus credits (N-13).** Keep a per-year pair: when the year changes, close the previous year first: if `varBonus > 0` then (if `varCommitted = 0` → `varBlock = "N-13"`, else `pct = varBonus / varCommitted × 100`, `varBonusPctMax = MAX(varBonusPctMax, pct)`); reset both. Then if `Line_SKU__c = "CMP-CRED"`: `Bonus__c` ? `varBonus += Quantity` : `varCommitted += Quantity`.

After the loop: close the last year for both steps 4 and 5 (same assignments once more).

### 1.3 Segment and Q-10 binding (DEC-18)

| Case | Result |
|---|---|
| `Deal_Type__c = new` | `varPlatformSku` must be one SKU (not blank, not MULTI), else `varBlock = "Q-10"` |
| expansion / renewal, one platform SKU on the quote | use it |
| `Amended_Contract__c` set (any deal type, as DD-004) | Get `getAmended`: Contract where Id = `getQuote.Amended_Contract__c`. Q-10 if: not found, `Status ≠ "Activated"`, `AccountId ≠ getQuote.AccountId`, `Platform_SKU__c` blank, or the quote's start date outside the contract's `StartDate`..`EndDate`. Else, if the quote has no platform line, `varPlatformSku = getAmended.Platform_SKU__c` |
| expansion / renewal, no platform line and no Amended Contract | Q-10 |

Never query the account's contracts: only the one contract named on the quote (DEC-18).
Then Get `getSegment`: Deal Desk Rule where DeveloperName = `"N_06_" & SUBSTITUTE(varPlatformSku, "-", "_")`;
`varSegment = getSegment.Text_Value__c`.

### 1.4 Non-standard terms (N-rules)

Each "flag" below means: `varNFired = true` and append `"<rule>: <detail>"` to each approver variable named in the record's `Approvers__c` (Decide on `CONTAINS(Approvers__c, "Finance")` etc.).

| Rule | Condition (Decide) | Approvers from |
|---|---|---|
| N-01 | `Payment_Terms_Days__c ≠ N_01_STD.Number_Value__c` and inside `N_01_B1` (> Lower, ≤ Upper) or `N_01_B2` (> Lower) | the band's record |
| N-02 | `Billing_Frequency__c` = `N_02_QUARTERLY.Text_Value__c` or `N_02_MONTHLY.Text_Value__c` | that record |
| N-03 (a) | `Term_Months__c > N_03_MAX.Number_Value__c` | `N_03_MAX` |
| N-03 (b) | `Term_Months__c` not in `N_03_STD.Text_Value__c` (`NOT(CONTAINS(";" & Text_Value__c & ";", ";" & TEXT(Term_Months__c) & ";"))`) and not a co-term expansion (`Deal_Type__c = "expansion"` and `End_Date__c = getAmended.EndDate`) | `N_03_STD` |
| N-04 | `varInvRecurring > 0` and (`varARR1 / (varInvRecurring / (Term_Months__c / 12)) < N_04.Number_Value__c` or `varStepDown`) | `N_04` |
| N-05 | `Uplift_Cap_Pct__c` not blank and (`Uplift_Cap_Pct__c < N_05_MIN_CAP.Number_Value__c` or `Uplift_Cap_Cycles__c ≠ N_05_CYCLES.Number_Value__c` (blank counts as ≠: every renewal) or `Uplift_Cap_On_Usage__c`) | `N_05_MIN_CAP` (each true condition adds its own reason line) |
| N-06 | `NOT(Auto_Renewal__c)`, or `varSegment` set and `Non_Renewal_Notice_Days__c` outside `N_06_<sku>` Lower..Upper | `getSegment` |
| N-07 | `Opt_Out__c` (allowed shape only; other shapes are stopped by `Blocking_Rule__c`) | `N_07` (Get it too) |
| N-08 | `Credit_Rollover_Pct__c > 0` and ≤ `N_08.Upper__c` | `N_08` (Get it too) |
| N-09 | `Liability_Cap_Months__c > N_09.Number_Value__c`, or `Uncapped_Liability__c`, `MFN__c`, `Custom_SLA_Credits__c`, `Custom_Data_Residency__c` (one reason line each) | `N_09` |
| N-11 | `Governing_Law__c` not blank and `≠ N_11.Text_Value__c` | `N_11` |
| N-12 | `Start_Date__c − Quote_Date__c > N_12.Number_Value__c` | `N_12` |
| N-13 | `varBonusPctMax > 0`: band `N_13_B1` (> 0, ≤ 5), `N_13_B2` (> 5, ≤ 10), `N_13_B3` (> 10, `Allowed__c = false` → `varBlock = "N-13"`) | the band |

### 1.5 Deal size and Deal Desk (A-02, A-03, A-04)

- A-02: `varTCV ≥ A_02.Lower__c` → add `"A-02: TCV {varTCV} ≥ {A_02.Lower__c}"` to CRO; set `varAFired`.
- A-03: `varTCV ≥ A_03.Lower__c` → add to CFO; set `varAFired`.
- A-04: `varNFired` or `varAFired` → add `"A-04: <rules> triggered"` to Deal Desk.

### 1.6 Write the result

Formula `fxApprovers` (Text): join the role names whose variable is not blank with `;`, in the rules
order Deal Desk; Finance; CFO; CRO; Legal.

Decide `isBlocked`: `varBlock` not blank, or N-13 not allowed, or `getQuote.Blocking_Rule__c` not blank and different from the stored `Flow_Blocking_Rule__c` (so a Q-10 from the last run doesn't block a quote that has since been fixed; the formula rules Q-01, Q-08, N-10, N-07 and N-08 never share a code with Q-10 / N-13).

| Branch | Update the quote (`recordId`) |
|---|---|
| blocked | `Flow_Blocking_Rule__c = varBlock`, `Required_Approvers__c = ""`, `Approval_Reasons__c = "not routed: blocked"`, `Segment__c = varSegment` |
| not blocked | `Flow_Blocking_Rule__c = ""`, `Required_Approvers__c = fxApprovers`, `Approval_Reasons__c` = one line per role "Role: reasons" (text template `ttReasons`; a role with no reasons leaves an empty line), `Segment__c = varSegment` |

Then Update `colLinesToUpdate` if it isn't empty. Matches DD-004: an invalid quote is not routed (DEC-24 decision 3).

---

## Flow 2. `DD_Quote_After_Save` (Quote, after save, create and update)

**Entry:** formula `ISNEW() || ISCHANGED(Payment_Terms_Days__c) || ISCHANGED(Billing_Frequency__c) || ISCHANGED(Term_Months__c) || ISCHANGED(Start_Date__c) || ISCHANGED(End_Date__c) || ISCHANGED(Quote_Date__c) || ISCHANGED(Deal_Type__c) || ISCHANGED(Amended_Contract__c) || ISCHANGED(Auto_Renewal__c) || ISCHANGED(Non_Renewal_Notice_Days__c) || ISCHANGED(Uplift_Cap_Pct__c) || ISCHANGED(Uplift_Cap_Cycles__c) || ISCHANGED(Uplift_Cap_On_Usage__c) || ISCHANGED(Opt_Out__c) || ISCHANGED(Credit_Rollover_Pct__c) || ISCHANGED(Liability_Cap_Months__c) || ISCHANGED(Uncapped_Liability__c) || ISCHANGED(MFN__c) || ISCHANGED(Custom_SLA_Credits__c) || ISCHANGED(Custom_Data_Residency__c) || ISCHANGED(Governing_Law__c) || ISCHANGED(Currency_Code__c) || ISCHANGED(Status)`.
The outputs of Flow 1 (`Required_Approvers__c` etc.) are not in the list, so Flow 1's update doesn't re-trigger this Flow.

Paths:

1. **Route (always):** Subflow `DD_Route_Quote` with `recordId = $Record.Id`.
2. **A-05 supersede:** Decide `isApprovedVersionChanged`: `TEXT(PRIOR($Record.Status))` in ("In Review", "Approved") and any of term, start, end or quote date changed and Status did not change in this save → Get the quote's `Quote_Approval__c` with `Status__c` in (Pending, Approved) → set each to Superseded (Update; nothing is locked, because there is no Approval Process) → Update the quote `Status = "Draft"`. The AE resubmits; new approval records are created.
3. **Submit:** Decide `isSubmitted`: `ISCHANGED(Status)` and `Status = "Needs Review"`. First `updSupersedeAll` (DEC-52 A): Update `Quote_Approval__c` where `Quote__c = $Record.Id` and `Status__c ≠ Superseded` → `Status__c = Superseded`, so a resubmit starts a clean round and the earlier decisions stay as history. Then get the quote again (`getQuoteNow`, fresh Flow 1 output).
   - Required Approvers blank → Update quote `Status = "Approved"` (no non-standard terms; DL-08 walkthrough step 1).
   - Otherwise loop the five roles (a Text collection Deal Desk, Finance, CFO, CRO, Legal); for each role contained in `Required_Approvers__c`: Get the queue (Group where Type = "Queue" and DeveloperName = `SUBSTITUTE(role, " ", "_") & "_Approvals"`), then add a `Quote_Approval__c` to a collection: `Quote__c`, `OwnerId` = the queue's Id, `Role__c`, `Status__c = Pending`, `Rules__c` = that role's output from the subflow (`outDealDesk` etc.), `Submitted_At__c = NOW()`, `Target_Business_Days__c` from `A_08_<role>`. Create the whole collection in one Create Records, so every role starts at the same moment. Update the quote `Status = "In Review"`.
   - A-07: if `ExpirationDate < TODAY()`, Custom Error "A-07: this quote has expired; issue a new version" instead of submitting.

The validation rules `DD_Block_*` stop the Status change in step 3 if `Blocking_Rule__c` is set, so a blocked quote can't be submitted.

## Flow 3. `DD_Quote_Line_After_Save` (Quote Line Item, after save create/update + a second Flow on after delete)

**Entry (update):** `ISNEW() || ISCHANGED(Quantity) || ISCHANGED(UnitPrice) || ISCHANGED(Discount) || ISCHANGED(Contract_Year__c) || ISCHANGED(Bonus__c) || ISCHANGED(Free_Months__c)`. `Applicable_List__c` is not in the list (Flow 1 writes it).

1. Subflow `DD_Route_Quote` with `recordId = $Record.QuoteId`.
2. A-05: if the parent quote's Status is In Review or Approved, run the same supersede steps as Flow 2 path 2.
   Elements (in source, both line Flows): `getParentQuote` (Quote where Id = `$Record.QuoteId`) → Decision `dQuoteLocked` (Status = In Review or Approved) → `updSupersedeLine` (Quote Approval where `Quote__c = $Record.QuoteId` and Status Pending or Approved → Superseded) → `updQuoteToDraft`. The quote's update to Draft runs Flow 2's route path only (it isn't a submit), and Flow 4 ignores Superseded.

Build a second record-triggered Flow `DD_Quote_Line_After_Delete` (after delete) with the same two steps, using `$Record.QuoteId`. Salesforce runs a delete-triggered Flow before the line is removed, so the line is still in the database: the subflow call also passes `varExcludeLineId = $Record.Id`, and Flow 1's `getLines` leaves that line out.

## Flow 4. `DD_Quote_Approval_Decided` (Quote Approval, after save, update)

**Entry:** `ISCHANGED(Status__c)` and `Status__c` in (Approved, Rejected).
It runs because Flow 7 saves the record normally (DEC-47 B).

1. Get siblings: `Quote_Approval__c` where `Quote__c = $Record.Quote__c` and `Status__c ≠ Superseded`.
2. Decide:
   - any sibling Rejected → Update quote `Status = "Rejected"`.
     Then `updSupersedePending` (DEC-52 A): Update the other `Quote_Approval__c` where `Quote__c = $Record.Quote__c` and `Status__c = Pending` → Superseded, so nobody decides on a quote that is already Rejected.
   - none Pending (all Approved) → Update quote `Status = "Approved"`.
   - otherwise: nothing (the quote stays In Review; never Approved while a child is Pending).

A-06 is not here: the validation rule `DD_A06_No_Self_Approval` on Quote Approval stops the save itself.

## Flow 5. `DD_Contract_Check_Latest` (Contract Check, after save, create and update)

**Entry:** `ISNEW() || ISCHANGED(Run_At__c) || ISCHANGED(Outcome__c) || ISCHANGED(Cleared_At__c) || ISCHANGED(Clear_Reason_Code__c)`.

1. Get `getChecks`: Contract Check where `Opportunity__c = $Record.Opportunity__c`, sort `Run_At__c` descending, then `Check_Key__c` descending (tie-break for the same run time).
2. Loop: first record → `Is_Latest__c = true`; every other record with `Is_Latest__c = true` → false. Collect changed records only, Update once.
3. Get the latest (first) record's outcome and `Is_Cleared__c`. Update the Opportunity:
   `Latest_Check_Outcome__c` = outcome; `Latest_Check_Cleared__c` = `Is_Cleared__c`;
   `Booking_Status__c` (only if it isn't already Booked): cleared → Ready to Book; else PASS → Ready to Book, REVIEW → Review, BLOCK → Blocked.

A validation rule can't read child records, which is why this copy exists (card A).

## Flow 6. `DD_Opportunity_Closed_Won` (Opportunity, before save, create and update)

**Entry:** `IsWon = true` and (`ISNEW()` or `ISCHANGED(IsWon)`), and `Booking_Status__c` is Not Ready or blank.
Assign `$Record.Booking_Status__c = "Checking"`. No check record is created here (DEC-23 decision 3); the import creates it.

---

## Flow 7. `DD_Approval_Decide` (screen Flow) and the "Approve / Reject" action

**Why a screen Flow (DEC-47 B):** it saves the decision as a normal record update, so the A-06
validation rule and Flow 4 always run. Each role's approval is its own record, created together, so
approvals stay parallel (DEC-23 decision 1 B): the quote waits for the slowest approver, not the sum.

**Action and layout:** Quick action `Quote_Approval__c.Approve_Reject` (Flow action → `DD_Approval_Decide`), placed first in the Quote Approval layout's actions; the layout shows Approver, Decided At, Decision Comment and Business Days in the Information section. Both are retrieved into `salesforce/force-app` (`quickActions/`, `layouts/`).

**Access:** every `DD_` permission set grants Flow Access to this Flow (`flowAccesses`). Without it, a user without Run Flows (any standard profile) doesn't see the action at all; the admin tests hid this.

**Input variable:** `recordId` (Text). **Runs in:** system context without sharing (users only have
read access to Quote Approval fields, so the Flow is the one way to decide).

| # | Element | Settings |
|---|---|---|
| 1 | Get `getApproval` | Quote Approval where **Id** = `recordId` (not `Quote__c`) (fields include `Quote__r.ExpirationDate`, `Quote__r.Status`) |
| 2 | Decide `isOpen` | `Status__c = Pending` and quote Status = In Review; else Screen "This approval is no longer open (status: {Status})" → end |
| 3 | Get `getQueue` + `getMember` | Group where Type = "Queue" and DeveloperName = `SUBSTITUTE(Role__c, " ", "_") & "_Approvals"`; GroupMember where GroupId = queue Id and UserOrGroupId = `$User.Id`. None → Screen "Only members of the {Role} Approvals queue can decide this" → end |
| 4 | Decide `isExpired` (A-07) | `Quote__r.ExpirationDate < TODAY()` → Screen "A-07: the quote expired on {date}; the AE issues a new version" → end |
| 5 | Screen `decide` | Radio "Decision": Approve / Reject. Text area "Comment" (required when Reject, max 255). Shows Role, Rules, Submitted At, Target Business Days |
| 6 | Business days (A-08, DEC-48 A) | Formula `fxWeekdays` (Number): weekdays between `DATEVALUE(Submitted_At__c)` and `TODAY()`, same expression as below. Get `getHolidays`: Deal Desk Rule where `Rule_Id__c = "A-08"` and `Date_Value__c > DATEVALUE(Submitted_At__c)` and `Date_Value__c <= TODAY()` (all records). Assign `varHolidayCount` = count of `getHolidays` (Assignment operator "Equals Count"). Formula `fxBusinessDays = MAX(0, fxWeekdays - varHolidayCount)` |
| 7 | Update `getApproval` | `Status__c` = Approved / Rejected, `Approver__c = $User.Id`, `Decided_At__c = NOW()`, `Decision_Comment__c` = comment, `Business_Days__c = fxBusinessDays` |
| 8 | Fault path on 7 (DEC-51 B) | Error screen "The decision was not saved: `{!fxFaultReason}`". `fxFaultReason` keeps the text between `FIELD_CUSTOM_VALIDATION_EXCEPTION: ` and `. You can look up` (the validation rule's own message, e.g. A-06 or "Say why you reject: the comment is required."); any other fault shows the full `$Flow.FaultMessage` |

`fxWeekdays`:
```
(5 * FLOOR((TODAY() + 1 - DATE(1900,1,8)) / 7) + MIN(5, MOD(TODAY() + 1 - DATE(1900,1,8), 7)))
- (5 * FLOOR((DATEVALUE({!getApproval.Submitted_At__c}) + 1 - DATE(1900,1,8)) / 7) + MIN(5, MOD(DATEVALUE({!getApproval.Submitted_At__c}) + 1 - DATE(1900,1,8), 7)))
```
It counts the weekdays after the submit date up to and including today (1900-01-08 was a Monday; the
`+ 1` on both sides makes a weekend submission count correctly). Checked against a day-by-day count
for 5,000 random date pairs; example: submitted Fri 9 Oct 2026, decided Tue 1 Dec 2026 = 37 weekdays.
Holiday records exist only for weekday holidays, so subtracting their count is exact.
Dates are in the running user's time zone; set every test user to Europe/Madrid.

**Action and inbox (Setup clicks):**
1. Object Manager → Quote Approval → Buttons, Links, and Actions → New Action: type Flow, Flow `DD_Approval_Decide`, label "Approve / Reject". Add it to the Quote Approval page layout (Mobile & Lightning Actions).
2. Quote Approval tab → list view "My queues: pending": filter Owner = "My queues" (or one view per queue) and Status = Pending. This is each approver's inbox.
3. Optional: Setup → Queues → tick "Send Email to Members" for an email on new items.

## After building

Run `tools/sf/load_test_data.md` steps 7 to 9 again (re-saves every quote, so the Flows run) and
paste the parity table into the thread. Then retrieve (`salesforce/README.md` step 5).

A-07 note: Flow 2 stops submission of an expired quote and Flow 7 stops a decision on one, so an
approval can't outlive the quote's validity (30 days).
