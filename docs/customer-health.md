# Customer health score

The health score is a stated, exact-arithmetic summary of how a
customer relationship is going, beside — not instead of — the
credit score. Every component is an exact fraction; the score is
basis points 0–10000, renormalised over the components present.
Migration 70 stores snapshots.

```bash
standfast customer-health score 1
standfast customer-health snapshot 1
standfast customer-health snapshot-all
standfast customer-health trend 1
standfast report health-watchlist --below-bp 6000
standfast notify health-reminders
```

## Components and weights

Weights in basis points of the score: payment 4000, utilisation
2500, disputes 2000, tenure 1500.

- Payment: the share of due issued invoices (positive total, due
  date reached) settled in full — payments plus credit notes — by
  the due date. A customer with nothing due yet has no payment
  component (`None`), and the remaining weights renormalise; no
  history is not bad history.
- Utilisation: hires started in the last 364 days over 12, capped
  at 1 — one hire a month is full utilisation.
- Disputes: the closed share of the customer's disputes; a clean
  record scores 1.
- Tenure: days since the customer record was created over 730,
  capped at 1 — two years is full tenure.

Bands: `strong` at 8000bp and above, `stable` at 6000, `watch`
at 4000, otherwise `at_risk`. The watchlist lists non-closed
customers below the threshold, worst first.

## Snapshots

One snapshot per customer per day; a same-day duplicate is
refused (`health_snapshot_exists`) unless `--replace` is explicit.
Trend shows stored snapshots with exact score deltas. Export
carries `customer_health_snapshots`; doctor checks bands match
stored scores; metrics and the `customers_health_watch` KPI count
customers whose latest snapshot is watch or at risk. API:
`health.score`, `health.watchlist`, `health.snapshot`,
`health.snapshot_all`, `health.trend`.
