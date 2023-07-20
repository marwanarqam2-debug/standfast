# Budgeting and job costing

Budgets are a named run of whole calendar months (1–36) with one
amount per category per month. Categories are a closed list, each
revenue or cost: `hire_revenue`, `transport_revenue`,
`other_revenue`, `labour`, `fuel`, `repairs`, `cross_hire`,
`subcontractors`, `purchases`, `other_cost`. Amounts are
non-negative; a negative cost budget is a data-entry error, not a
saving.

```
standfast budget create --name "FY27 plan" --start-month 2026-04 --months 12
standfast budget spread 1 --category hire_revenue --total 360000.00
standfast budget line 1 --category labour --month 2026-04 --amount 42000.00
standfast budget allocate 1 --yard-id 1 --bp 6000
standfast budget activate 1
standfast report budget-variance 1
standfast report budget-forecast 1 --as-of 2026-09-15
standfast report budget-allocations 1
```

`spread` divides a total evenly across the budget's months in exact
cents, remainder cents landing on the earliest months, so the lines
always sum to the total asked for. A budget starts as a draft you can
edit freely; **activating freezes lines and allocations**, so variance
reports compare actuals against the plan that was approved, not one
quietly edited to match. Closing ends the period; a closed budget
stays readable.

Allocations split a budget across yards as cost centres in basis
points, totalling at most 10000. The allocations report splits the
budget totals by those shares in exact cents (largest remainder) and
reports any unallocated remainder rather than hiding it.

## Actuals and variance

Actuals are operational, not accounting: each category names its
source so the number can be traced back to records.

- `hire_revenue` — issued invoices by issued month at subtotal
  (ex-tax; deposits are not revenue), less credit notes by issued
  month. Draft and void invoices never count.
- `transport_revenue` — delivered deliveries by scheduled month at
  their snapped tariff charge. If transport is also invoiced as a
  manual line this double-counts; budget one or the other.
- `labour` — approved/paid timesheet entries by entry month at
  snapshotted cost.
- `fuel` — fuel logs by logged month.
- `repairs` — completed/scrapped repair orders by completed month.
- `cross_hire` — each order's period cost (received units × weekly
  rate × chargeable weeks) spread over its period by overlapping
  days, half-up per month.
- `subcontractors` — approved/paid subcontractor invoices by
  received month.
- `purchases` — purchase orders sent in the month at subtotal ex-tax.
- `other_revenue` / `other_cost` — no operational feed. Their actual
  is reported as `null` with `actual_measured: false`, never as a
  measured zero.

The variance report gives budget, actual, variance cents and basis
points per category/month, marks each variance favourable or not by
kind (revenue above budget is good; cost above budget is not), and
totals revenue, cost and surplus. The rolling forecast combines
elapsed months' actuals with the remaining months' budget, and also
annualises the elapsed run-rate; with no elapsed months the run-rate
is `null`, not a fabricated zero.

## Job costing

```
standfast costing estimate --hire-id 12 --labour 1800.00 --transport 450.00
standfast costing hire 12
standfast costing job 34
standfast report costing-margin --limit 20
```

An estimate records what a hire or job was expected to cost by
element (labour, transport, materials, other). Actual cost elements
are traceable to records: labour from approved/paid timesheet
entries on the hire's jobs, transport from delivered deliveries at
their snapped tariff charge (an internal transfer price — it is also
what the customer is charged, not a fuel bill), cross-hire period
cost, signed-off subcontractor agreed prices, and completed repair
orders sourced from the hire as damage. Materials/other estimates
have no direct actual element; they compare in the total only, never
as invented per-element actuals.

Hire revenue is the live invoice subtotal (ex-tax, credit notes
deducted) when one exists, otherwise the hire lines priced over the
chargeable weeks — labelled `revenue_basis` either way, because an
estimate and an invoice are not the same kind of number. The margin
report ranks hires worst-first, which is where money leaks.

`document budget-variance ID` renders the variance and forecast as a
numbered internal document (text/HTML/JSON, record only).
