# Salesforce slice (DD-005)

A Developer Edition org running both jobs with configuration only (no Apex):
quotes route to the right approvers in parallel, and a Closed Won deal can't be booked until its
contract check passes or Deal Desk clears it with a reason.

Synthetic data only (DD-003). No CPQ: price and discount approvals happen upstream (DEC-15).

## What's where

| Part | How it gets into the org | Files |
|---|---|---|
| Objects, fields, validation rules, custom permissions, permission sets, queues | Deployed from source (DEC-44 A) | `force-app/main/default/objects`, `customPermissions`, `permissionsets`, `queues` |
| Rule thresholds and the A-08 holiday calendar (`Deal_Desk_Rule__mdt`, 60 records) | Generated from rules v1.5, then deployed (DEC-48 A) | `../tools/sf/rules_to_cmdt.py` → `force-app/main/default/customMetadata` |
| Flow 1 `DD_Route_Quote` (the routing subflow, about 120 elements) | Written as source, deployed, reviewed in Flow Builder (DEC-49 B) | `force-app/main/default/flows/DD_Route_Quote.flow-meta.xml` |
| Flows 2 to 7 (incl. the Approve / Reject screen Flow), the "Approve / Reject" action and the Quote Approval layout | Built in Setup from the spec, then retrieved (DEC-44 A, DEC-47 B); all in source now | `../docs/sf_flow_spec.md` → `force-app/main/default/flows`, `quickActions`, `layouts` |
| Things the CLI can't set (below) | Setup clicks | this README |
| Test data | CLI bulk loads | `../tools/sf/load_test_data.md` |
| DD-008 results | CLI bulk upsert | `../tools/sf/import_checks.md` |

## Why configuration, not code

| Need | Tool | Why not code |
|---|---|---|
| Booking gate | Validation rule naming the `Book_Deal` custom permission | An admin can read and audit it; nothing to deploy as Apex or test-cover |
| Who may clear a check | Validation rules + `Clear_Contract_Check` custom permission | Named permission, not a profile, so the audit question "who can clear?" is one permission set |
| Thresholds | Custom Metadata generated from the JSON | One source of truth; a rules change is regenerate + deploy, and the org shows `Rules_Version__c` |
| Blocking quote rules | One formula field `Quote.Blocking_Rule__c` + one validation rule per rule | Drafts show the problem; submission is stopped; the parity test reads one field |
| Routing, latest check, Closed Won | Record-triggered Flows | Standard admin tooling, visible in Flow Builder |

## 1. One-time setup on your Mac

You need: a free Developer Edition org (sign up at developer.salesforce.com/signup) and the Salesforce CLI.

```zsh
node -v                    # needs Node 18 or later; if missing, use the macOS installer from developer.salesforce.com/tools/salesforcecli instead
npm install --global @salesforce/cli
sf --version               # expect @salesforce/cli/2.x
cd ~/Desktop/DealDeskS/deal-desk-check/salesforce
sf org login web --alias dd-dev --set-default
```

The login opens a browser; the CLI keeps the token in its own store (outside the repo, `salesforce/.sf/` is git-ignored). No `.env` variables are needed for this card.

## 2. Setup clicks before the deploy

Do these in Setup first, because the deploy references them.

1. **Enable Quotes:** Setup → Quick Find "Quote Settings" → Enable Quotes → Save (no need to add it to page layouts in the wizard). On the same page tick **Enable quotes without parent opportunities**: without it the quote Owner can't be changed, and the A-06 and approve tests need the quote owned by the AE.
2. **Field history on Opportunity:** Setup → Object Manager → Opportunity → Fields & Relationships → Set History Tracking → make sure "Enable Opportunity Field History" is ticked (it usually is). The deploy then switches tracking on for the six DD-005 fields.
3. **Company currency:** Setup → Company Information → Currency Locale = Spanish (Spain) or any EUR locale. Leave multi-currency OFF (enabling it can't be undone). N-10 uses the text field `Quote.Currency_Code__c` instead.

## 3. Deploy

```zsh
cd ~/Desktop/DealDeskS/deal-desk-check
source .venv/bin/activate
python tools/sf/rules_to_cmdt.py --check        # Custom Metadata matches rules v1.6: 60 records
cd salesforce
sf project deploy start --source-dir force-app --target-org dd-dev --wait 10
```

If the deploy reports errors, copy the error table into the thread. Known risks, because the source was written without an org to test against:

| Risk | What you'd see | Fix |
|---|---|---|
| A formula over the compile size limit | `Blocking_Rule__c` "Compiled formula is too big" | Split it in two formula fields |
| Field history limit | "maximum fields tracked" | Untick history on one Opportunity field |

## 4. Setup clicks after the deploy

1. **Users.** A Developer Edition org has 2 full Salesforce licences. Create a second user "Ada AE" (Salesforce licence, Standard User profile). You (admin) play Deal Desk, Finance, CFO, CRO and Legal; Ada owns the quotes and opportunities, which is what A-06 and the "owner can't clear" rule need.
2. **Permission sets:** assign `DD Account Executive` to Ada; assign `DD Deal Desk`, `DD Finance` and `DD Legal` to yourself. (`DD Sales Manager` exists for completeness; `DD Executive` is for CFO / CRO approvers on a real org and needs no assignment here, because you play those roles.) Every `DD_` permission set grants Flow Access to `DD_Approval_Decide`, so approvers on a standard profile (without Run Flows) see and can use Approve / Reject; the Flow itself checks queue membership. Admins don't get custom permissions automatically, so the gate really is tested.
3. **Queue members:** Setup → Queues → add yourself to all five "… Approvals" queues. Ada is in none.
   **Time zones:** set both users to (GMT+01:00) Central European Time (Europe/Madrid), so business days count in Madrid dates.
4. **Page layouts** (Object Manager → object → Page Layouts → drag fields). The Opportunity, Contract Check and Quote Approval layouts are now in source and come with the deploy; only Quote and Quote Line Item stay manual:
   - Opportunity: a "Booking" section with Deal ID, Booking Status, Latest Check Outcome, Latest Check Cleared, Booked ARR, ACV, TCV, Concession Value, Term, Booking Date, Amended Contract; related list Contract Checks.
   - Contract Check: all fields; Security Flag near the top; related list Findings.
   - Quote: a "Deal desk terms" section with the N-rule fields; a "Routing" section with Blocking Rule, Required Approvers, Approval Reasons, Segment; related list Quote Approvals.
   - Quote Line Item: Line No., Contract Year, Applicable List, Line Kind, Bonus Credits, Free Months, Discount Approved By, CPQ Approval Ref.
5. **Flows and the Approve / Reject action:** build them from `docs/sf_flow_spec.md` (Flow 7 lists the action and the queue list view).

## 5. Retrieve what you built in Setup

```zsh
cd ~/Desktop/DealDeskS/deal-desk-check/salesforce
sf project retrieve start --metadata Flow QuickAction Layout ListView --target-org dd-dev
```

This pulls every Flow, action, layout and list view in the org, including standard ones; commit only the `DD_` Flows, the Quote Approval action, and the layouts and list views you changed.

All eight `DD_` Flows (active versions), `Quote_Approval__c.Approve_Reject` and `Quote_Approval__c-Quote Approval Layout` are in source. `DD_Route_Quote` is kept as the hand-written file: a retrieve gives the same Flow with elements re-sorted, `"` escaped as `&quot;` and `0` as `0.0`, so don't commit that noise.

## 6. Every Q4: next year's holiday calendar (A-08 business days)

Rules v1.5 (and v1.6) hold the Spanish national holidays for 2026 to 2028. The test
`test_holiday_calendar_covers_next_year` fails once the calendar doesn't cover next calendar year,
so `pytest` tells you when it's due (first in January 2028). Each October to December:

1. Take next year's national holidays from the BOE resolution (published in the autumn); keep only
   the days common to every region, as in v1.5.
2. Copy the current rules file to the next version (e.g. `deal_desk_rules_v1.7.json`), add the dates
   to `business_hours.holiday_dates`, add a `change_log` entry, and point `DEFAULT_RULES` in
   `tools/sf/rules_to_cmdt.py` at the new file.
3. Regenerate and deploy:
   ```zsh
   python tools/sf/rules_to_cmdt.py
   pytest -q
   cd salesforce && sf project deploy start --source-dir force-app/main/default/customMetadata --target-org dd-dev --wait 10
   ```
Old years stay in the list, so past approvals keep their business-day counts.

## 7. DD-010: booking queue, actions, log and Finance export

What it adds (`docs/cards/04_roadmap_cards.md`, DD-010, DEC-59 to DEC-62): `Contract_Check__c.Summary__c`; Opportunity
fields Latest Check Reason, Queue Entered At, Days in Queue, Next Owner, Booked By, Send Back Reason Code / Note and
ARR Year 1 to 4; Booking Status value Sent Back; object `Booking_Event__c`; validation rule `DD_Send_Back_Rules` and a
stricter gate (book only from Ready to Book); Flows 8 to 11 (`DD_Opportunity_Booking_Stamp`, `DD_Booking_Status_Log`,
`DD_Book_Deal`, `DD_Send_Back`) and changes to Flows 5 and 6; actions Book deal and Send back to AE on the Opportunity
layout; list view "Booking queue"; report folder DD Booking with "Booking queue by status"; rules v1.6 Custom Metadata.

```zsh
cd ~/Desktop/DealDeskS/deal-desk-check
source .venv/bin/activate
pytest -q                                        # all tests, offline
python tools/sf/rules_to_cmdt.py --check         # rules v1.6
cd salesforce
sf project deploy start --source-dir force-app --target-org dd-dev --dry-run --wait 10   # check first
sf project deploy start --source-dir force-app --target-org dd-dev --wait 10
cd ..

# FIRST: ARR schedule on the 15 DL opportunities, and Queue Entered At for deals that were already Closed Won.
# The backfill reads the run time of the checks already in out/contract_checks.csv, so run it before the
# comparator writes a new run time below.
python tools/sf/build_test_data.py --ae-username "$SF_AE_USERNAME"
sf data upsert bulk --sobject Opportunity --file out/sf/08_opportunities.csv --external-id Deal_Id__c --wait 10
sf data upsert bulk --sobject Opportunity --file out/sf/11_queue_backfill.csv --external-id Deal_Id__c --wait 10

# THEN: results again, now with the one-line Summary (same keys, so the checks are updated, not duplicated)
python -m dealdesk.compare --all --out out
sf data upsert bulk --sobject Contract_Check__c --file out/contract_checks.csv --external-id Check_Key__c --wait 10
```

On dd-dev (2026-12-07) the comparator ran first, so the backfill took that day's run time; it was corrected with a
one-off file setting Queue Entered At to the first import, 2026-12-01T23:42:16Z.

Setup clicks after the deploy:
1. **Dashboard** (Reports → Dashboards → New, folder DD Booking, name "Booking queue"): component 1 = report "Booking queue
   by status", horizontal bar, Booked ARR by Booking Status; component 2 = the same report, metric, Sum of Booked ARR
   ("ARR waiting to book"); component 3 = the same report, table, Booking Status with Record Count and Oldest (days).
   Save, then retrieve it. The dashboard folder has its own API name (`DDBookingDashboards` on dd-dev; the report
   folder is `DD_Booking`), so list it first:
   `sf org list metadata --metadata-type Dashboard --folder DDBookingDashboards --target-org dd-dev`, then
   `sf project retrieve start --metadata "Dashboard:DDBookingDashboards/<name>" --metadata "DashboardFolder:DDBookingDashboards" --target-org dd-dev`.
   The retrieved files are in `force-app/main/default/dashboards/`. The org username is kept out of source: the
   dashboard's `<owner>` and `<runningUser>` and the folder's `<sharedTo>` hold the placeholder
   `REPLACE_WITH_ORG_USERNAME`. Put your own org username there before deploying these two files, and put the
   placeholder back after any new retrieve (don't commit the username).
2. **Pin the list view:** Opportunities tab → list view "Booking queue" → pin it, so Deal Desk and Finance land on it.

Month-end export (Finance, any month with bookings):

```zsh
python tools/sf/booking_export.py --period 2026-12 --target-org dd-dev
# -> out/finance/booking_export_2026-12.csv (git-ignored) and reports/booking_recon_2026-12.md (committed)
```

The export holds only synthetic deal data and the internal name of the Finance user who booked; no customer contacts.

## Data protection

Synthetic DD-003 data only. Billing contacts are not loaded (nothing in the slice needs them). The org is a Salesforce Developer Edition (data processed by Salesforce in its hosting region); delete the org or its records when the project ends.
