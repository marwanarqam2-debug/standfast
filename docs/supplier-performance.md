# Supplier performance

Supplier performance is derived live from the purchasing record
— orders, receipts, rejects and prices — never stored as a
score someone typed. A review case snapshots that derived
score when opened and records a segregated judgement; the case
changes no prices and blocks no orders by itself. Migration 71.

```bash
standfast supplier-review scorecard 1
standfast supplier-review ranking
standfast goods-receipt rejects 1 --line TUBE-48:2 \
    --reason "bent tubes at the gate"
standfast supplier-review open --supplier-id 1
standfast --actor pat supplier-review decide 1 \
    --decision approved --reason "scorecard reviewed"
standfast report supplier-ranking
standfast report supplier-reviews
standfast notify supplier-review-reminders
```

## The scorecard

Exact fractions until the final half-up basis-point figure;
every count is stated beside the score.

- Lead time, weight 4000bp: completed orders with an expected
  date whose last receipt arrived on or before it, over
  completed orders with an expected date.
- Quality, weight 3500bp: received minus rejected over
  received, across receipt lines. Rejects are recorded against
  a receipt with a reason, capped at what the line received;
  they are quality evidence, not stock movement, and never
  touch the pools. No receipts means the leg is `None` — a
  supplier with no deliveries is not assumed perfect.
- Price, weight 2500bp: 10000 minus the amount-weighted
  absolute variance, in basis points, between purchase-order
  line prices on sent, non-cancelled orders and the current
  active supplier price. Lines with no current price are
  excluded and counted as `unpriced_lines`, never treated as
  zero variance.

Missing legs drop out and the remaining weights renormalise.
With no legs at all the score and band are `None`. Bands:
8500bp and above preferred, 7000 approved, 5000 watch, below
that a suspend candidate. Ranking is score descending with
unscored suppliers last and no rank invented for them.

## Review cases

One open case per supplier; opening snapshots the score.
Deciding — preferred, approved, watch or suspend — is
segregated from the opener in the service and the schema,
with `report supplier-review-ageing` bucketing open reviews
by age,
needs a reason, and cannot predate opening. Cancelling needs
a reason. Reminders queue reviews still open after thirty
days once per ISO week; nothing is sent anywhere.

## Wiring

Export carries `supplier_review_cases`; doctor checks
segregation, one open review per supplier, and rejects within
receipts; metrics count long-open reviews, watch-or-suspend
decisions and rejected quantities, with the
`supplier_reviews_open_over_30_days` KPI. API:
`supplier.scorecard`, `supplier.ranking`,
`supplier_review.open`, `supplier_review.list`,
`supplier_review.get`, `supplier_review.decide`,
`supplier_review.cancel`, `supplier_review.summary`.
