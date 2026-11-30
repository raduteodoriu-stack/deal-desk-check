# Salesforce slice (DD-005)

A Developer Edition org running both jobs with configuration only (no Apex):
quotes route to the right approvers in parallel, and a Closed Won deal can't be booked until its
contract check passes or Deal Desk clears it with a reason.

Synthetic data only (DD-003). No CPQ: price and discount approvals happen upstream (DEC-15).

## What's where

| Part | How it gets into the org | Files |
|---|---|---|
| Objects, fields, validation rules, custom permissions, permission sets, queues | Deployed from source (DEC-44 A) | `force-app/main/default/objects`, `customPermissions`, `permissionsets`, `queues` |
| Rule thresholds (`Deal_Desk_Rule__mdt`, 37 records) | Generated from the rules JSON, then deployed | `../tools/sf/rules_to_cmdt.py` → `force-app/main/default/customMetadata` |
| Flows (5) and Approval Processes (5) | Built in Setup from the spec, then retrieved (DEC-44 A) | `../docs/sf_flow_spec.md` → `force-app/main/default/flows`, `approvalProcesses` |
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
brew install sf            # or: npm install --global @salesforce/cli
sf --version               # expect @salesforce/cli/2.x
cd ~/Desktop/DealDeskS/deal-desk-check/salesforce
sf org login web --alias dd-dev --set-default
```

The login opens a browser; the CLI keeps the token in its own store (outside the repo, `salesforce/.sf/` is git-ignored). No `.env` variables are needed for this card.

## 2. Setup clicks before the deploy

Do these in Setup first, because the deploy references them.

1. **Enable Quotes:** Setup → Quick Find "Quote Settings" → Enable Quotes → Save (no need to add it to page layouts in the wizard).
2. **Field history on Opportunity:** Setup → Object Manager → Opportunity → Fields & Relationships → Set History Tracking → make sure "Enable Opportunity Field History" is ticked (it usually is). The deploy then switches tracking on for the six DD-005 fields.
3. **Company currency:** Setup → Company Information → Currency Locale = Spanish (Spain) or any EUR locale. Leave multi-currency OFF (enabling it can't be undone). N-10 uses the text field `Quote.Currency_Code__c` instead.

## 3. Deploy

```zsh
cd ~/Desktop/DealDeskS/deal-desk-check
source .venv/bin/activate
python tools/sf/rules_to_cmdt.py --check        # Custom Metadata matches rules v1.4: 37 records
cd salesforce
sf project deploy start --source-dir force-app --target-org dd-dev --wait 10
```

If the deploy reports errors, copy the error table into the thread. Known risks, because the source was written without an org to test against:

| Risk | What you'd see | Fix |
|---|---|---|
| Quote can't be the master of a master-detail | `Quote_Approval__c.Quote__c` error | Change the field to a required Lookup (Restrict delete) and set the object's sharing to ReadWrite |
| A formula over the compile size limit | `Blocking_Rule__c` "Compiled formula is too big" | Split it in two formula fields |
| Field history limit | "maximum fields tracked" | Untick history on one Opportunity field |

## 4. Setup clicks after the deploy

1. **Users.** A Developer Edition org has 2 full Salesforce licences. Create a second user "Ana AE" (Salesforce licence, Standard User profile). You (admin) play Deal Desk, Finance, CFO, CRO and Legal; Ana owns the quotes and opportunities, which is what A-06 and the "owner can't clear" rule need.
2. **Permission sets:** assign `DD Account Executive` to Ana; assign `DD Deal Desk`, `DD Finance` and `DD Legal` to yourself. (`DD Sales Manager` exists for completeness.) Admins don't get custom permissions automatically, so the gate really is tested.
3. **Queue members:** Setup → Queues → add yourself to all five "… Approvals" queues. Ana is in none.
4. **Page layouts** (Object Manager → object → Page Layouts → drag fields):
   - Opportunity: a "Booking" section with Deal ID, Booking Status, Latest Check Outcome, Latest Check Cleared, Booked ARR, ACV, TCV, Concession Value, Term, Booking Date, Amended Contract; related list Contract Checks.
   - Contract Check: all fields; Security Flag near the top; related list Findings.
   - Quote: a "Deal desk terms" section with the N-rule fields; a "Routing" section with Blocking Rule, Required Approvers, Approval Reasons, Segment; related list Quote Approvals.
   - Quote Line Item: Line No., Contract Year, Applicable List, Line Kind, Bonus Credits, Free Months, Discount Approved By, CPQ Approval Ref.
5. **Flows and Approval Processes:** build them from `docs/sf_flow_spec.md`.

## 5. Retrieve what you built in Setup

```zsh
cd ~/Desktop/DealDeskS/deal-desk-check/salesforce
sf project retrieve start --metadata Flow ApprovalProcess:Quote_Approval__c.* Layout --target-org dd-dev
```

If the wildcard on ApprovalProcess is refused, list them by name (`ApprovalProcess:Quote_Approval__c.DD_Approve_Deal_Desk` and so on). Commit the retrieved files.

## Data protection

Synthetic DD-003 data only. Billing contacts are not loaded (nothing in the slice needs them). The org is a Salesforce Developer Edition (data processed by Salesforce in its hosting region); delete the org or its records when the project ends.
