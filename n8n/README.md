# DD-009 — n8n runs the contract check

Every 15 minutes n8n asks Salesforce which Closed Won deals (not Booked) have a contract File version
that has not been checked, downloads it, sends it to the Python check service, writes the check and its
findings back, and posts the result to Slack and email. Flow 5 sets the Booking Status from the outcome,
exactly as for the CSV import. Nothing is ever booked automatically. Decisions: DEC-67 to DEC-72 (DD-001).

```
Schedule (15 min) ─► SF: open Closed Won deals ─► SF: contract Files ─► Plan (dd-check)
  ─► per deal: SF: download contract ─► Check (dd-check, 3 tries) ─┬─► Dry run? ── yes ─► Message
                                     └─ fails ─► Park as REVIEW ───┘        └─ no ─► SF: save check ─► SF: save findings ─► Message
Message ─► Slack #deal-desk, Email Deal Desk
```

![n8n workflow for DD-009](../docs/sf_screenshots/12_n8n_workflow.png)

*n8n workflow for DD-009. Every 15 minutes, or on demand with Run now, it finds Closed Won deals that are not Booked and have a contract version that has not been checked, runs the check, saves the check and its findings to Salesforce, and posts the result to Slack and email. A check that fails 3 times is parked as REVIEW. A dry-run switch (`DD_DRY_RUN`) writes nothing. The workflow stops explicitly if Salesforce refuses a write. Nothing is booked automatically.*

| Piece | File |
|---|---|
| Check service (`/plan`, `/check`, `/error`, `/health`) | `dealdesk/pipeline/` (tests: `tests/test_pipeline.py`) |
| n8n + service in Docker | `n8n/docker-compose.yml`, `n8n/check.Dockerfile` |
| Workflow (import into n8n) | `n8n/dd009_contract_check.workflow.json` (no credentials inside) |
| Contracts as Files | `tools/sf/upload_contracts.py` |
| New field | `Contract_Check__c.Contract_Version_Id__c` |

## 1. Settings in `.env` (git-ignored)

| Variable | What | Secret? |
|---|---|---|
| `N8N_ENCRYPTION_KEY` | encrypts the credentials n8n stores; `openssl rand -base64 32` | yes |
| `SF_INSTANCE_URL` | `Instance Url` from `sf org display --target-org dd-dev`, e.g. `https://<your-domain>.my.salesforce.com` | no |
| `SF_API_VERSION` | `v62.0` (default) | no |
| `DD_DRY_RUN` | `true` = read Salesforce, run the check, notify, write nothing. Starts `true` | no |
| `DD_NOTIFY_EMAIL` | the Gmail address that sends and receives the result emails | personal |
| `SLACK_WEBHOOK_URL` | the #deal-desk incoming webhook (step 5) | yes |
| `DD_LLM_LIVE` | `1` (default) = a changed clause goes to Mistral under the €4 guard; `0` = replay only | no |
| `MISTRAL_API_KEY` etc. | already there from DD-007 | yes |

The Salesforce client secret and the Gmail app password are typed into n8n's credential screens only;
n8n stores them encrypted in its own volume. They are never in the repo or in `.env`.

## 2. Deploy the new field (from `salesforce/`)

```bash
cd salesforce
sf project deploy start --target-org dd-dev \
  --metadata CustomField:Contract_Check__c.Contract_Version_Id__c \
  --metadata PermissionSet:DD_AE --metadata PermissionSet:DD_Deal_Desk --metadata PermissionSet:DD_Finance \
  --metadata PermissionSet:DD_Legal --metadata PermissionSet:DD_Sales_Manager --metadata PermissionSet:DD_Executive \
  --metadata "Layout:Contract_Check__c-Contract Check Layout"
cd ..
```

## 3. Put the contracts on the deals

```bash
python tools/sf/upload_contracts.py --target-org dd-dev --dry-run   # 15 x "create"
python tools/sf/upload_contracts.py --target-org dd-dev             # 15 Files "Contract DL-nn"
```

## 4. External Client App for n8n (Setup, once)

1. Setup → **External Client App Manager** → **New External Client App**. Name `DD n8n`, contact email yours, distribution **Local**.
2. **Enable OAuth**. Callback URL `http://localhost:5678/rest/oauth2-credential/callback`.
   Scopes: **Full access (full)**, **Manage user data via APIs (api)** and **Perform requests at any time
   (refresh_token, offline_access)**. n8n's Salesforce credential always asks for `full`; without it the sign-in
   fails with `OAUTH_APPROVAL_ERROR_GENERIC`. `full` gives n8n what the signed-in user can do, nothing more.
3. Flow settings: **Enable Authorization Code and Credentials Flow**; tick **Require secret for Web Server Flow**
   and **Require secret for Refresh Token Flow**. PKCE, refresh token rotation and a 30-day idle limit are
   switched on by Salesforce and greyed out. Save.
4. Policies tab: Permitted users **All users can self-authorize**; refresh token policy **Expire refresh token if
   not used for 30 Day(s)** (the org enforces the idle limit; n8n uses it every 15 minutes, so it stays alive;
   after 30 days without a run, click **Reconnect** on the credential). IP relaxation: keep **Enforce**. Save.
5. Settings tab → OAuth Settings → **Consumer Key and Secret**: you need both in step 6. Don't paste them anywhere else.
   (New apps can take a few minutes before sign-in works.)

## 5. Slack and Gmail

- **Slack:** create a workspace and a channel `#deal-desk`. At api.slack.com/apps → **Create New App** → From scratch →
  **Incoming Webhooks** on → **Add New Webhook to Workspace** → `#deal-desk`. Put the URL in `.env` as `SLACK_WEBHOOK_URL`.
- **Gmail:** 2-Step Verification must be on. Google Account → Security → **App passwords** → create one named `n8n`.
  You type it into n8n in step 6; it is not stored anywhere else.

## 6. Start n8n and the check service

```bash
docker compose --env-file .env -f n8n/docker-compose.yml up -d --build
curl -s localhost:8765/health        # {"ok": true, "rules_version": "1.4", ...}
```

Open http://localhost:5678 and create the n8n owner account (local only). Then (screens as in n8n 3.5.4):

1. **Build a workflow** → **⋯** (top right) → **Import from File…** → `n8n/dd009_contract_check.workflow.json`.
2. Open **SF: open Closed Won deals** → credential dropdown → **Create new credential** (Salesforce OAuth2 API):
   environment **Production**, Client ID = consumer key, Client Secret = consumer secret → **Connect my account**
   → log in to dd-dev → **Allow**. Pick the same credential in the other four `SF:` nodes.
3. Open **Email Deal Desk** → **Connect to SMTP**: user = your Gmail address, password = the Gmail app password,
   host `smtp.gmail.com`, port `465`, SSL/TLS on. The red `$env` previews in that node are normal: n8n only fills
   environment values when the workflow runs.
4. **Save** (Cmd+S).

## 7. Runs (record each one in `docs/e2e_run.md`)

| Run | How | Expect |
|---|---|---|
| Dry run | `DD_DRY_RUN=true`, **Execute workflow** | one "[dry run, nothing written]" message per open deal; no new records |
| Live | set `DD_DRY_RUN=false` in `.env`, `docker compose --env-file .env -f n8n/docker-compose.yml up -d`, **Execute workflow** | one new check per open deal, outcomes = `tests/answer_keys.csv`; Booking Status set by Flow 5 |
| Idempotent | **Execute workflow** again | the plan is empty; no new checks |
| Corrected contract | `python tools/sf/upload_contracts.py --target-org dd-dev --deal DL-07 --file tests/pipeline/DL-07_contract_v2.txt --reason "VAT ID corrected"`, execute | `DL-07` PASS, Ready to Book |
| Forced failure | same command with `--deal DL-09 --file tests/pipeline/DL-09_contract_blank.txt --reason "scan without text"`, execute | Check fails 3 times, deal parked in Review with `pipeline_error` |
| Schedule | **Publish** the workflow | runs every 15 minutes (Executions list); each run ends after Plan until a contract changes |
| Restore | upload `tests/deals/DL-09/contract.txt` again (`--reason "original contract restored"`), execute | DL-09 back to BLOCK C-13 |

To check a version again after a `pipeline_error`, upload the File again (a new version) or delete that check.
A `pipeline_error` check carries the reason in Summary and `pipeline_error` in Failed Rules; it has no finding rows.

Results of the first runs: `docs/e2e_run.md`. Tested with n8n 3.5.4 (pinned in `docker-compose.yml`; set
`N8N_VERSION` in `.env` to try another).

## 8. Stop

```bash
docker compose --env-file .env -f n8n/docker-compose.yml down      # keeps n8n's data volume
```

## Data protection

Contracts hold names and addresses (synthetic here). The check runs on your Mac; only clauses the
pre-check could not read go to Mistral (EU, DD-007 redaction), and only when the recorded answer no longer
matches. n8n keeps execution data, including the contract text, in its volume: delete old executions or
set `EXECUTIONS_DATA_MAX_AGE` to match the 30-day LLM log retention (DD-001).
