# Fixed assets and depreciation

The asset register capitalises what the yard owns: vehicles,
equipment, and batches of components bought together.

```bash
standfast asset create --kind equipment --name "Forklift" \
    --acquired 2026-01-15 --cost 12000.00 --residual 1200.00 --life-months 60
standfast asset create --kind component_batch --name "500 tubes" \
    --component-sku TUBE-48-3M --quantity 500 \
    --acquired 2026-01-15 --cost 9000.00 --life-months 120
standfast asset depreciate --period 2026-02
standfast report book-value --as-of 2026-02-28
standfast asset register-csv --path register.csv --as-of 2026-02-28
standfast asset dispose 1 --disposed-on 2028-03-10 --proceeds 3000.00 --reason "sold"
```

## Rules

- Cost and residual are integer cents; residual cannot exceed cost.
  A vehicle asset names `--vehicle-id`; a component batch names
  `--component-sku` and a quantity.
- Depreciation starts the month **after** acquisition and runs for
  `--life-months` months.
- **Straight line** spreads cost minus residual evenly, rounded
  half-up per month, with the final month absorbing the remainder so
  the schedule sums to the cent.
- **Reducing balance** charges `--reducing-balance-bp` per year
  (monthly charge = book value x bp / 120000, half-up), never below
  residual; the final month charges down to residual exactly.
- Book value is always cost less **posted** entries — the schedule
  is a plan, entries are the record.

## Monthly run and disposal

`asset depreciate --period YYYY-MM` posts that month for every
in-service asset whose schedule covers it. It is idempotent:
already-posted assets are skipped and counted, never double-posted
(the schema allows one entry per asset per month). Assets outside
their schedule and disposed assets are skipped with separate counts.

Disposal records proceeds and reason; gain/loss is proceeds less
book value at disposal. A disposed asset depreciates no further, so
run depreciation before disposing if the final month should post.

`report book-value` gives net book value by kind as of a date
(entries to that month). `asset register-csv` writes the register
for an accountant: formula-guarded CSV, atomic `0600`, refusing to
overwrite without `--overwrite`, book values as of the same date so
the file reconciles with the report.


## Catch-up and capitalising receipts

`asset depreciate-range --from YYYY-MM --to YYYY-MM` catches up
month by month (capped at 60 months); each month is the same
idempotent run, so re-running posts only what is missing.
`asset capitalise-receipt RECEIPT_ID --sku SKU --life-months N`
capitalises a received component batch at received quantity x the
purchase order's snapshotted unit price, acquired on the receipt
date; the same receipt line cannot be capitalised twice.
`report depreciation-by-month` totals posted entries per month and
`report depreciation-forecast` totals scheduled-but-unposted
amounts for in-service assets.
