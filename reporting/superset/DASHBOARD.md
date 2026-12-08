# Superset page: "Deal desk health" (DD-011, DEC-65 B)

One page that passes the 5-second test: in five seconds a RevOps lead sees whether quotes move fast,
which approver is slow, how often deals fail the first contract check and what is waiting to book.
All charts read the `kpis` schema built by dbt. "History" = generated Jan–Nov 2026 (DEC-64 A);
December 2026 = the Salesforce test deals.

## 1. Connect the database (once)
Settings → Database Connections → **+ Database** → PostgreSQL:
host `postgres`, port `5432`, database `dealdesk`, username `dealdesk`, password = `DD_PG_PASSWORD`
from `.env`, display name **Deal Desk warehouse**. Test connection → Connect.

## 2. Datasets (Datasets → + Dataset, schema `kpis`)
`kpi_summary`, `k01_quote_turnaround`, `k02_approval_cycle`, `k05_subscription_discount`,
`k06_check_outcome_mix`, `booking_queue_now`.

## 3. Charts (Charts → + Chart). Add each to a new dashboard "Deal desk health"
| # | Title | Type | Dataset | Settings |
|---|---|---|---|---|
| 1 | Quote turnaround, median (h) | Big Number | kpi_summary | Metric MAX(value); filters `source = all`, `label = Quote turnaround, median` |
| 2 | Approver steps within target | Big Number | kpi_summary | Metric MAX(value); filters `source = all`, `kpi = K-02`; number format `.0%` |
| 3 | First check PASS | Big Number | kpi_summary | Metric MAX(value); filters `source = all`, `kpi = K-06`; `.0%` |
| 4 | Days to book, median | Big Number | kpi_summary | Metric MAX(value); filters `source = all`, `kpi = K-08` |
| 5 | K-01 quote turnaround by month | Line Chart | k01_quote_turnaround | X-axis `month`; metrics MAX(median_hours), MAX(p90_hours); filter `source = all`; time range Jan–Nov 2026 (section 5) |
| 6 | K-02 approver step, median hours vs target | Line Chart | k02_approval_cycle | X-axis `month`; metric MAX(median_hours); dimension `role`; filter `source = all`; annotation or note: targets 9 h Deal Desk, 18 h others (A-08) |
| 7 | K-06 first contract check outcome | Bar Chart (stacked) | k06_check_outcome_mix | X-axis `month`; metrics MAX(pass_share), MAX(review_share), MAX(block_share); stacked; filter `source = all` |
| 8 | K-05 weighted subscription discount | Line Chart | k05_subscription_discount | X-axis `month`; metric MAX(weighted_discount); filter `source = all`; `.1%` |
| 9 | Booking queue now (Salesforce) | Table | booking_queue_now | Columns deal_id, booking_status, days_in_queue, booked_arr; filter `source = salesforce`; sort days_in_queue desc |

Layout: row 1 the four big numbers; row 2 charts 5 and 6; row 3 charts 7 and 8; row 4 chart 9.
Add a Markdown box at the top: "History Jan–Nov 2026 is generated (DEC-64 A); December 2026 is the
Salesforce test set. KPI definitions: DD-002 section 9."

## 4. Save the evidence
- Dashboards → "Deal desk health" → ⋯ → **Download → Export YAML**. The unzipped export is committed as
  [deal_desk_health_export/](deal_desk_health_export/) (dashboard, 9 charts, 6 datasets, database). Superset
  masks the database password (`XXXXXXXXXX`). To import it elsewhere: zip the folder, then Dashboards → Import,
  and enter the database password when asked.
- Screenshot: [11_superset_deal_desk_health.png](../../docs/sf_screenshots/11_superset_deal_desk_health.png).

## 5. Note on December
Monthly trend charts (5–8) use the time range 2026-01-01 ≤ month < 2026-12-01. December holds only the
Salesforce test set (one quote went through approval), so a December point would read as a trend break
(for example K-05 dropping to 0%). The Salesforce rows are shown in chart 9 and reconciled in
`kpis.booking_recon`.
