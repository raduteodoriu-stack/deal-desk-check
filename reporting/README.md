# Reporting: Postgres + dbt + Superset (DD-011)

The analytics layer for the deal desk. Salesforce is the system of record; this copy measures it.
Decisions: DEC-63 A (extract → raw → dbt), DEC-64 A (generated history, labelled), DEC-65 B (Superset),
DEC-66 A (K-08 from the Closed Won stamp, rules v1.7). KPI definitions: DD-002 section 9.

```
Salesforce (dd-dev) ──extract_sf.py──► out/analytics/raw/*.csv ─┐
data/analytics/history/*.csv (gen_history.py, synthetic) ────────┴─load_raw.py─► Postgres raw.*
raw.* ──dbt build──► staging.* (views) ─► marts.* (facts, dims) ─► kpis.* (K-01..K-08, summary, recon)
kpis.* ──► Superset page          kpis.booking_recon ──► booking_export.py --pg (4th reconciliation leg)
```

| Layer | Models |
|---|---|
| `raw` | account, product, opportunity, quote, quote_line, quote_approval, contract_check, booking_event (all text, `source` = salesforce / synthetic_history) |
| `staging` | `stg_*`: typed and renamed, one per raw table |
| `marts` | `fct_quotes` (one row per quote: submitted, turnaround, first pass, N-rules, subscription list/net), `fct_approvals` (one row per decided approver step: business hours vs A-08 target), `fct_bookings` (one row per Closed Won deal: first check, send-backs, corrections, days to book, ARR, TCV), `dim_date`, `dim_account`, `dim_product` |
| `kpis` | `k01_quote_turnaround` … `k08_days_to_book` (by month and source; source `all` = both), `kpi_summary` (headline numbers), `booking_queue_now` (queue age), `booking_recon` (Salesforce rows only) |
| `ref` | seed `es_holidays` (from the rules JSON; `tools/analytics/rules_to_seeds.py`) |

Tests run with `dbt build`: keys unique and not null, accepted values, relationships, business hours
pinned to hand-worked cases (same cases as the Python tests), K-08 never negative, and raw = mart to the
cent for the booked Salesforce deals.

## Run it (Mac, from the repo root)

1. **Secrets.** In `.env` (git-ignored) set `DD_PG_PASSWORD`, `SUPERSET_SECRET_KEY` (e.g. `openssl rand -base64 42`)
   and `SUPERSET_ADMIN_PASSWORD`; the other `DD_PG_*` defaults in `.env.example` are fine. If something
   already uses port 5432 on your Mac, set `DD_PG_PORT=5433`.
2. **Start Postgres and Superset** (Docker Desktop running). `superset.Dockerfile` adds the Postgres driver to the
   official Superset image, which ships without database drivers; set `SUPERSET_VERSION` in `.env` to change version:
   ```zsh
   docker compose --env-file .env -f reporting/docker/docker-compose.yml up -d --build   # builds Superset 6.1.0 + Postgres driver
   docker compose --env-file .env -f reporting/docker/docker-compose.yml run --rm superset-init   # first time only
   ```
3. **Python packages** (adds dbt; needs Python 3.10+, the Mac uses Homebrew 3.12): `pip install -r requirements.txt` in the `.venv`.
4. **Load and build:**
   ```zsh
   python tools/analytics/extract_sf.py --target-org dd-dev
   python tools/analytics/load_raw.py
   set -a; source .env; set +a
   dbt build --project-dir reporting --profiles-dir reporting
   ```
5. **Fourth reconciliation leg:** `python tools/sf/booking_export.py --period 2026-12 --target-org dd-dev --pg`
6. **Dashboard:** open http://localhost:8088 (admin / `SUPERSET_ADMIN_PASSWORD`) and follow
   [superset/DASHBOARD.md](superset/DASHBOARD.md).

The history is committed and reproducible: `python tools/analytics/gen_history.py --check` fails if a
fresh run differs. Change an assumption in `ASSUMPTIONS` (top of the script), regenerate, reload.

## Data protection

Synthetic data only. The extract holds no contacts (no billing contact or signatory fields are queried);
`booked_by` is an internal user name. `out/analytics/` is git-ignored. Postgres and Superset run on the
Mac in Docker volumes; `docker compose ... down -v` deletes them.
