# Load the DD-003 test data into the org (DD-005)

Synthetic data only. Every file is keyed, so re-running a step updates instead of duplicating,
except the two price-book-entry inserts (step 5), which Salesforce refuses to duplicate anyway.
Run from the repo root with the venv on, after the deploy in `salesforce/README.md`.

| Step | Loads | Rows |
|---|---|---|
| 1 | Builds the CSVs into `out/sf/` (git-ignored) | |
| 2 | Accounts, contracts (Draft, then Activated) | 30, 6, 5 |
| 3 | Products, price books | 11, 2 |
| 4 | Standard price book ID | |
| 5 | Price book entries (standard, then MoP Standard + MoP Academic) | 11, 22 |
| 6 | Opportunities (15 QT open, 15 DL Closed Won), owned by the AE | 30 |
| 7 | Quotes, owned by the AE | 15 |
| 8 | Price book entry IDs, then quote lines | 42 |
| 9 | Parity query and report | |

```zsh
cd ~/Desktop/DealDeskS/deal-desk-check
source .venv/bin/activate

# 1. build the CSVs (no IDs needed yet). The AE user (Ada) owns every opportunity and quote, so A-06
#    and the "owner can't clear" rule are tested against her; her username is org-specific, so it
#    stays out of the repo (Setup → Users → Ada AE → Username)
export SF_AE_USERNAME=ada.ae@your-org.example
python tools/sf/build_test_data.py

# 2. accounts and contracts (a contract can't be created Activated, so it's two passes)
sf data upsert bulk --sobject Account  --file out/sf/01_accounts.csv          --external-id Account_Ref__c  --wait 10
sf data upsert bulk --sobject Contract --file out/sf/02_contracts_draft.csv    --external-id Contract_Ref__c --wait 10
sf data upsert bulk --sobject Contract --file out/sf/03_contracts_activate.csv --external-id Contract_Ref__c --wait 10

# 3. products and price books
sf data upsert bulk --sobject Product2   --file out/sf/04_products.csv   --external-id SKU__c           --wait 10
sf data upsert bulk --sobject Pricebook2 --file out/sf/05_pricebooks.csv --external-id Pricebook_Key__c --wait 10

# 4. the standard price book's ID (Salesforce links every first price to it)
sf data query --query "SELECT Id FROM Pricebook2 WHERE IsStandard = true"
#    copy the Id (starts with 01s), then:
python tools/sf/build_test_data.py --std-pricebook-id 01sXXXXXXXXXXXXXXX

# 5. price book entries: standard first, then the two MoP price books
sf data import bulk --sobject PricebookEntry --file out/sf/06_pbe_standard.csv --wait 10
sf data import bulk --sobject PricebookEntry --file out/sf/07_pbe_custom.csv   --wait 10

# 6. opportunities (the DL deals arrive Closed Won; the Closed Won Flow sets Booking Status = Checking)
sf data upsert bulk --sobject Opportunity --file out/sf/08_opportunities.csv --external-id Deal_Id__c --wait 10

# 7. quotes (all in Draft, so the blocking rules show in Blocking_Rule__c instead of stopping the load)
#    the owner column needs Quote Settings → "Enable quotes without parent opportunities" (salesforce/README.md)
sf data upsert bulk --sobject Quote --file out/sf/09_quotes.csv --external-id Quote_Key__c --wait 10

# 8. quote lines need the price book entry IDs
sf data query --query "SELECT Id, Pricebook2.Pricebook_Key__c, Product2.SKU__c FROM PricebookEntry WHERE Pricebook2.IsStandard = false" \
  --result-format csv --output-file out/sf/pbe_ids.csv
python tools/sf/build_test_data.py --std-pricebook-id 01sXXXXXXXXXXXXXXX --pbe-ids out/sf/pbe_ids.csv
sf data upsert bulk --sobject QuoteLineItem --file out/sf/10_quote_lines.csv --external-id Line_Key__c --wait 10

# 9. parity: the routing Flow's result for every quote vs DD-004
sf data query --query "SELECT Quote_Key__c, Required_Approvers__c, Blocking_Rule__c, Segment__c FROM Quote WHERE Quote_Key__c LIKE 'QT-%' ORDER BY Quote_Key__c" \
  --result-format csv --output-file out/sf/parity_quotes.csv
python tools/sf/parity_check.py out/sf/parity_quotes.csv --write-report
```

Step 9 needs the routing Flows from `docs/sf_flow_spec.md` to be active before steps 7 and 8. If you
loaded the quotes before building the Flows, re-run steps 7 and 8: the upserts re-save every record,
which runs the Flows.

## When a load reports failures

`sf data upsert bulk` prints the job ID and the number of failed records. To see why:

```zsh
sf data bulk results --job-id 750XXXXXXXXXXXXXXX
```

It writes the failed rows with the error to a CSV in the current folder. Common causes:

| Error | Cause | Fix |
|---|---|---|
| `INVALID_FIELD ... Deal_Id__c` | Deploy didn't run or failed | Re-run the deploy |
| `FIELD_INTEGRITY_EXCEPTION` on PricebookEntry | Custom price before the standard price | Run `06_pbe_standard.csv` first |
| `DUPLICATE_VALUE` on PricebookEntry | Step 5 run twice | Ignore: the entries already exist |
| `FIELD_CUSTOM_VALIDATION_EXCEPTION` on Quote | A blocking rule fired on a non-Draft quote | The loads keep quotes in Draft; check the Status column |

## Clean-up

Delete the test records in reverse order (lines, quotes, opportunities, contracts, accounts) with
`sf data delete bulk`, or delete the whole Developer Edition org when the project ends.
