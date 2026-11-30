# Answer key sign-off

The owner checks every figure in `workings/` against the rules file and signs off before DD-004 starts. Claude drafted; the owner decides.

| Batch | Cases | Rules version | Reviewed by | Date (Europe/Madrid) | Result | Notes |
|---|---|---|---|---|---|---|
| 1 | DL-01 … DL-15 | 1.4 | Radu | 2026-11-30 | approved | All five review groups as recommended; no key changes |
| 2 | QT-01 … QT-15 | 1.4 | Radu | 2026-11-30 | approved | Includes JSON-wins approvers for QT-05 and QT-09 |

## Drafting decisions (DEC-24, owner approved 2026-11-30)
- Decision 1, option C: a credit discount beyond the tier is a % off the applicable list, like every other line. DL-05 year 3 = 200,000 x 0.90 x (1 - 5%) = 171,000.00
- Decision 2, option A: CPI is unknown at quote time, so the fixed cap % decides N-05. DL-03 "4% or CPI + 2 pp" routes to Deal Desk + Finance
- Decision 3, option A: figures are left empty in `quote_keys.csv` for invalid quotes (not routed, not booked)

## Calibration
**Result (2026-11-30, Radu): no change; rules stay v1.4.** No rule value needed changing to build this set. If the owner changes a value during review, it is released as rules v1.5 with a change-log reason and the affected keys are logged in `CHANGES.md`.
