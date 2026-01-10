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

## Contract profitability

`contract profitability ID [--from DATE] [--to DATE]` rolls every
non-draft, non-cancelled hire linked to the contract (starting in
the window; default the whole term) through the same per-hire cost
stack, then subtracts the rebate actually accrued. Allocation is
stated in every result:

- damage and waiver net are hire cost elements, counted once, on
  the hire that incurred them;
- rebate counts only frozen accruals whose period lies inside the
  window — a preview of unaccrued rebate is reported beside the
  margin (`rebate_preview_cents`), never inside it, so accruing
  later cannot restate a margin already reported.

Margin is cents and basis points (`null` at zero revenue).
`contract profitability-list` / `report contract-profitability`
rank every contract worst margin first. `contract cohorts --by
status|start_year|customer` / `report contract-cohorts` group the
same margins for portfolio review.

`contract renewal ID --as-of DATE` combines margin, commitment
pace and days to expiry into a deterministic recommendation —
`renew`, `renegotiate`, `do_not_renew_on_current_terms` or
`insufficient_data` — with its reasons and thresholds attached
(renew at 1500bp margin, renegotiate below it, do not renew below
break-even; spend behind commitment pace downgrades a renew to
renegotiate). It is decision support, not a decision: the numbers
behind it are in the result so a human can disagree knowingly.

`document contract-profitability ID` renders the margin statement
with cost elements, per-hire margins and the renewal inputs. API:
`contract.profitability`, `contract.profitability_list`,
`contract.renewal`, `contract.cohorts`. Metrics carry contract
expiry horizon and hires-under-contract counts, with the
`contracts_expiring_within_90_days` KPI. `doctor` checks that
every contract-linked hire, quote and invoice belongs to the
contract's customer.
