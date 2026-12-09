# DD-009 end-to-end run

n8n 3.5.4 + the check service (`dd-check`) in Docker on the owner's Mac, Salesforce Developer Edition org
`dd-dev`, rules v1.4, 15 synthetic DL contracts uploaded as Files (`tools/sf/upload_contracts.py`).
Runbook: `n8n/README.md`. Test method row "Pipeline" (`docs/cards/05_test_method.md`).
Times are Europe/Madrid. Execution numbers are n8n's.

## Summary

| # | Run | n8n execution | Result |
|---|---|---|---|
| 1 | Dry run (`DD_DRY_RUN=true`) | 1, 2026-12-09 00:16 | PASS: 10 open deals checked, 10/10 outcomes = answer keys, 10 Slack + 10 emails tagged "[dry run]", save steps skipped, Salesforce unchanged |
| 2 | Live run | 2, 00:25 | PASS: +10 checks (15 → 25), +25 findings (27 → 52), 10/10 outcomes and failed rules = answer keys, Booking Status unchanged |
| 3 | Same poll again | 3, 00:29 | PASS: plan empty, nothing written, no messages (idempotent per contract version) |
| 4 | Corrected contract (DL-07 v2) | 4, 10:38 | PASS: only DL-07 planned; PASS, latest; Booking Status Ready to Book |
| 5 | Forced failure (DL-09 blank File) | 5, 10:52 | PASS: 3 tries 5 s apart (HTTP 400), parked as REVIEW `pipeline_error`; Booking Status Review |
| 6 | DL-09 restored (real contract re-uploaded as version 3) | 6, 10:55 | PASS: only DL-09 planned; check `DL-09-R004` BLOCK C-13, latest; Booking Status back to Blocked (28 checks in all) |
| 7 | First scheduled poll (workflow published 10:59, "Every 15 minutes") | 7 (trigger), 11:14 | PASS: plan empty, no check, download or message nodes ran; still 28 checks |

Open deals = Closed Won and not Booked: 15 DL deals minus the 5 booked in DD-010 (DL-01, 02, 03, 08, 12).

## Run 2: live run, check by check

| Deal | Expected (answer key) | Outcome | Failed rules | Findings | Booking Status (Flow 5) |
|---|---|---|---|---|---|
| DL-04 | BLOCK C-05; C-06 | BLOCK | C-05, C-06 | 2 | Blocked |
| DL-05 | BLOCK C-08; C-10 | BLOCK | C-08, C-10 | 2 | Blocked |
| DL-06 | BLOCK C-08; C-09; C-10 | BLOCK | C-08, C-09, C-10 | 5 | Blocked |
| DL-07 | BLOCK C-03 | BLOCK | C-03 | 1 | Blocked |
| DL-09 | BLOCK C-13 | BLOCK | C-13 | 2 | Blocked |
| DL-10 | BLOCK C-14 | BLOCK | C-14 | 1 | Blocked |
| DL-11 | BLOCK C-15 | BLOCK | C-15 | 1 | Blocked |
| DL-13 | BLOCK C-18 | BLOCK | C-18 | 1 | Blocked |
| DL-14 | REVIEW C-19; C-20 | REVIEW | C-19, C-20 | 9 | Review |
| DL-15 | REVIEW C-21 | REVIEW | C-21 | 1 | Review |

Every new check carries `Contract_Version_Id__c` (the File version it read), rules version 1.4, and is the only
latest check on its deal. DL-10, DL-11 (and DL-12 offline) replayed the recorded Mistral answers: €0.00 spent.

## Runs 4 and 5: a corrected contract and a failure

- **DL-07 v2** (`tests/pipeline/DL-07_contract_v2.txt`, VAT ID ESB12345687 → ESB12345678, uploaded as a new
  version "VAT ID corrected"): check `DL-07-R003` PASS, no findings; the two earlier BLOCK checks are no longer
  latest; Flow 5 set Ready to Book. Finance books it from the DD-010 queue; nothing booked automatically.
- **DL-09 blank** (`tests/pipeline/DL-09_contract_blank.txt`, a "scan without text"): the service refused the
  empty text three times (400, 5 s apart), n8n took the error path to `/error`, and saved a REVIEW check with
  Failed Rules `pipeline_error` and the reason in Summary (no finding rows). Flow 5 set Review. A person
  checks the contract; the version is recorded, so the next polls don't retry it.
- Afterwards DL-09's real contract was uploaded again as version 3 ("original contract restored") and
  re-checked in execution 6: `DL-09-R004` BLOCK C-13, latest; Booking Status Blocked. The demo data is back
  to its normal state.

## What this shows

- A contract File on a Closed Won deal is checked without anyone running a command, and the result lands on
  the deal with rule IDs, expected vs found, and the File version it read.
- Same version, no second check; a new version, a new check that becomes the latest.
- Failures never pass: three tries, then Review for a person.
- The Booking Status logic is still Flow 5's (DD-005), so the gate, the queue (DD-010) and the KPIs (DD-011)
  did not change.

Proves "n8n, Workato, or Zapier" and "build integrations… test before rollout".
