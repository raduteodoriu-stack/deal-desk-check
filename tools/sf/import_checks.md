# Import DD-008 contract-check results into Salesforce (DD-005 A)

The DD-008 comparator writes two CSVs per run into `out/` (git-ignored, DEC-42). Two CLI upserts
load them (DEC-23 decision 2). Keys depend only on the deal, run ID, rule and item, so loading the
same run twice updates the same records: no duplicates.

| File | Object | Matched on | Linked to parent by |
|---|---|---|---|
| `out/contract_checks.csv` | `Contract_Check__c` | `Check_Key__c` (e.g. `DL-08-R001`) | `Opportunity__r.Deal_Id__c` |
| `out/contract_check_findings.csv` | `Contract_Check_Finding__c` | `Finding_Key__c` | `Contract_Check__r.Check_Key__c` |

Prerequisites: the deploy (`salesforce/README.md`), the 15 DL opportunities from
`load_test_data.md` step 6, and the "Contract Check: set latest" Flow (`docs/sf_flow_spec.md`, Flow 5).

```zsh
cd ~/Desktop/DealDeskS/deal-desk-check
source .venv/bin/activate

# 1. produce the CSVs (DD-008, offline, no API calls)
python -m dealdesk.compare --all --out out      # 15 deals; also refreshes the committed results (no change if nothing moved)

# 2. checks first, then findings (a finding needs its check to exist)
sf data upsert bulk --sobject Contract_Check__c         --file out/contract_checks.csv         --external-id Check_Key__c   --wait 10
sf data upsert bulk --sobject Contract_Check_Finding__c --file out/contract_check_findings.csv --external-id Finding_Key__c --wait 10

# 3. reconcile: the org must hold exactly what the CSVs hold
sf data query --query "SELECT Opportunity__r.Deal_Id__c, Check_Key__c, Outcome__c, Is_Latest__c, Opportunity__r.Booking_Status__c FROM Contract_Check__c ORDER BY Check_Key__c" \
  --result-format csv --output-file out/sf/checks_in_org.csv
sf data query --query "SELECT COUNT() FROM Contract_Check_Finding__c"
```

Check after step 3:

| Check | Expected (v1.4 answer keys) |
|---|---|
| Contract checks | 15 rows, one per DL deal, all `Is_Latest__c = true` |
| Findings | the same count as data rows in `out/contract_check_findings.csv` (`wc -l` minus 1) |
| Booking Status | PASS → Ready to Book, REVIEW → Review, BLOCK → Blocked, matching `tests/answer_keys.csv` |
| Re-run of step 2 | same counts; no new records |

## A second run for the same deal

When a contract is corrected and the check re-runs, DD-008 writes a new run ID (`DL-08-R002`). The
upsert creates a new `Contract_Check__c`; Flow 5 makes it the latest, unticks `R001`, and sets the
Booking Status from the new outcome. The old check and its findings stay for the audit trail.

## If the check file names a deal that isn't in the org

The row fails with `INVALID_FIELD` / "Foreign key external ID: DL-xx not found". Load the
opportunity first (`load_test_data.md` step 6), then re-run the upsert.

Proves the JD line "check every closed-won deal against the signed contract before it's booked":
the result of the offline check lands on the deal Finance books from, by a repeatable command.
