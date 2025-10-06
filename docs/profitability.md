# Hire profitability

`costing profitability ID` answers "did this hire make money?" with
the full cost stack, not just the obvious parts. Every figure is
integer cents; every element states where it came from.

## Revenue

Revenue is the hire's invoiced line value when invoices exist,
otherwise the accrued hire charge; the basis is stated in the
result (`invoiced` or `accrued`). This is the same definition job
costing uses — both call one shared function so the two reports can
never disagree about revenue.

## Cost elements

- **labour, transport, cross_hire, subcontract, damage** — the
  job-costing actual elements for the hire's jobs and records.
- **waiver_net** — damage-waiver offsets paid minus premiums
  collected on the hire. Negative when the cover was profitable,
  which is honest: a waiver that never claims is income, not cost.
  Premiums from cancelled waivers count, matching the waiver income
  report.
- **depreciation** — a share of fixed-asset depreciation for assets
  linked to components on the hire. The method is stated in every
  result: for each depreciation entry on a linked asset whose month
  overlaps the hire period, the entry is prorated by overlap days
  over month days and by hire quantity over asset quantity (capped
  at 1), summed as exact fractions and rounded half-up once.
  Assets not linked to hire components contribute nothing — that
  boundary is stated rather than guessed around.

The result carries total cost, margin in cents and basis points
(`null` at zero revenue — a margin percentage of nothing is not
zero, it is undefined), the largest cost element, and whether the
hire lost money.

## Portfolio reports

- `costing margin-distribution` / `report margin-distribution`:
  hires bucketed by margin basis points, with no-revenue hires
  counted separately (never bucketed as zero margin) and the median
  margin stated.
- `costing loss-making` / `report loss-making-hires`: loss-making
  hires worst first, each with its largest cost element as the
  reason to look at first.
- `costing customer-profitability` / `report
  customer-profitability`: revenue, cost and margin rolled up per
  customer, worst margin first.

Period filters apply to hire start date. Draft and cancelled hires
are excluded everywhere — they never traded.
