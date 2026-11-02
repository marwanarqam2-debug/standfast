# Standfast

Standfast is a command-line system for running a scaffolding hire and
erection business: design take-offs and quotes, component stock, hire contracts,
erection and dismantle jobs, statutory inspections, crew
certification, permits, risk assessments and incidents, yards and
locations, deliveries and collections, workshop repairs, purchasing
from suppliers, vehicle and equipment maintenance, invoicing, payments
and credit control, price lists and discounts, customer notification
outbox (record only — Standfast never sends), stocktakes, crew
timesheets with overtime costing and payroll export, leave and
availability blocking the diary, a scheduling planner and day/week
boards, yard-to-yard transfer orders with an in-transit pool, demand
forecasting with stock-out risk and purchase recommendations,
framework contracts with rebate tiers and call-off orders, a fixed
asset register with depreciation, dispatch route planning with
vehicle assignment and driver-hours checks, site inductions, access
keys, toolbox talks, weather delays and snagging,
hire-purchase (rent-to-own) agreements with amortisation and
settlement rebates, waste consignments with diversion and carbon
reporting, a yard gate log, EDI order intake with idempotency keys,
KPI snapshots with thresholds and alerts, a saved-report builder over
an allowlisted catalogue, training courses with bookings, waitlists
and a member-by-requirement matrix, a signed webhook outbox, a local
token-authenticated JSON-RPC API, a compliance calendar fed by
every expiry in the system, temporary-roof and propping design
take-offs, handover pack manifests with content hashes, a
double-entry accounting journal derived idempotently from invoices,
payments, credit notes, hire-purchase, depreciation and paid pay
runs with period locking and a trial balance, payroll pay runs from
approved timesheets with yard-configured deductions and payslips,
erection planning with weighted sequenced steps and inspection
hold points, component batch testing with test regimes and a
quarantine pool that failed units cannot be hired from, vehicle
inspections with defect severities and an out-of-service gate,
driver licence categories checked at scheduling, customer service
requests with frozen SLA targets converting to jobs or hire
extensions, what-if simulation scenarios projecting revenue,
utilisation and stock-outs from the demand forecast without
touching live data, audit analytics over the mutation trail
(actor activity, entity heatmap, segregation findings, dormant
accounts), stock optimisation (exact safety-stock runs that apply
to draft purchase orders), item-by-item inspection checklists
with derived results and defect auto-creation, scheduled
customer portal packs with manifest hashes (record only, never
sent), derived green/amber/red scaffold tags with a do-not-use
gate on job start, yard capacity plans projecting overflow with
rebalancing into draft transfers, customer disputes with
segregated resolution and a dunning pause while open, weather
planning with threshold risk flags and postponement,
subcontractor framework rates, capacity calendars and an exact
performance scorecard, asset disposal lots with recorded bids,
segregated award and journal-linked settlement, internal
quality audits with findings, corrective actions and segregated
closure, customer onboarding with credit, insurance and survey
checks gating atomic account creation, multi-site programmes
with dependent phases, exact critical path and slippage
forecasts, damage waivers priced in basis points of hire value
with exact claim offsets and journal derivation, design load
checks for leg bearing, spreader sizing, tie duty and wind
(estimating aid, not structural certification), portal access
grants governing which pack sections a customer contact may see
with an allowed/denied access log (record only), a fleet
telematics log with exact plausibility-checked pings, journey
reconstruction and idle reporting, a design library freezing
finalised designs as templates that instantiate recomputed
drafts with traced uses, hire extension requests with segregated
approval, stock/credit rechecks and exactly-once application,
and export/import/backup/restore,
all in one local SQLite database.

It is built for a small yard that needs exact answers — how many boards are
actually available next Monday, which hires are overdue, what a return with
three damaged couplers costs — without an account or a network
connection (the API server and webhook dispatch run only when invoked). Every mutation is audited with the actor who made it, money is
handled in integer cents, and invalid input fails loudly with a typed error
and a documented exit code instead of being silently corrected.

## Install

```bash
pip install -e ".[dev]"
python -m standfast --help
```

Python 3.10 or newer is required. The runtime has no third-party
dependencies; the database is SQLite from the standard library.

## Quick start

```bash
python -m standfast --db yard.db init
python -m standfast --db yard.db --actor sam customer add --name "Acme Builders"
python -m standfast --db yard.db --actor sam component add \
    --sku TUBE-48-3M --name "Steel tube 3.0 m" --category tube \
    --stock 500 --weekly-rate 0.85 --replacement-cost 18.00
python -m standfast --db yard.db stock list
```

Crews, vehicles and the job diary work the same way:

```bash
python -m standfast --db yard.db --actor sam crew add --name Alpha \
    --member "Jo Mercer:supervisor" --member "Pat Doyle:scaffolder"
python -m standfast --db yard.db --actor sam job schedule --kind erect \
    --date 2026-01-05 --start 08:00 --end 12:00 --hire-id 1 --crew-id 1
python -m standfast --db yard.db inspection due
```

A crew or vehicle cannot be double-booked, job kinds are checked against
the hire state (no dismantling a scaffold that was never erected), and
inspections run on the seven-day statutory cycle: the next due date is
set automatically, may be brought forward with a reason after a failure,
and a hire cannot close with a critical defect still open.

Invoicing turns a returned hire into a bill -- hire weeks, damage and
loss at replacement cost, deposit applied against the gross total --
and tracks it through issue, part-payment, overdue and paid:

```bash
python -m standfast --db yard.db --actor sam invoice from-hire 1 --tax-rate-bp 2000
python -m standfast --db yard.db --actor sam invoice issue 1
python -m standfast --db yard.db --actor sam invoice pay 1 --amount 100.00 --reference BANK-1
python -m standfast --db yard.db report ageing
python -m standfast --db yard.db customer statement 1
```

Tax is charged once on the invoice subtotal, rounded half up to the
cent, so splitting a line never changes the tax. Overpayment is
refused rather than held as credit, corrections after issue are credit
notes with a reason, and a customer's unpaid invoices count against
their credit limit when new hires are reserved.

Quoting starts from the scaffold itself. Design take-offs estimate
component quantities, weight and crew-hours for six scaffold kinds —
independent tied facade, birdcage, stair tower, loading bay,
cantilever (with ballast computed from the overturning moment) and
chimney saddle — designs can be saved, revised and compared, and a
quote can be drafted straight from any of them:

```bash
python -m standfast design takeoff --facade-length 10 --height 6 --load-class medium
python -m standfast --db yard.db --actor sam quote from-design \
    --customer-id 1 --valid-until 2026-02-01 \
    --start 2026-02-02 --end 2026-02-16 --facade-length 10 --height 6
python -m standfast --db yard.db --actor sam quote send 1
python -m standfast --db yard.db --actor sam quote accept 1
python -m standfast --db yard.db --actor sam quote convert 1
python -m standfast --db yard.db metrics
```

The take-off is an estimating aid, not structural certification; it
says so in every result. Quotes enforce their validity at acceptance,
convert to a draft hire atomically and once only, and report their
acceptance and conversion rates. `metrics` snapshots the yard --
hires, stock utilisation, overdue inspections and invoices, revenue
invoiced and collected, audit volume -- derived from the live records.

Yards know where stock sits, and deliveries move it under payload
limits:

```bash
python -m standfast --db yard.db --actor sam yard add --name "North Yard"
python -m standfast --db yard.db --actor sam location add --yard-id 1 --code A1 --capacity 500
python -m standfast --db yard.db --actor sam component-location put-away \
    --sku TUBE-48-3M --location-id 1 --quantity 500
python -m standfast --db yard.db report reconciliation --discrepancies-only
python -m standfast --db yard.db --actor sam delivery plan --kind delivery \
    --hire-id 1 --vehicle-id 1 --driver-member-id 1 --from-yard-id 1 \
    --date 2026-01-05 --window-start 08:00 --window-end 10:00 --distance-km 12.5
python -m standfast --db yard.db delivery load-plan 1
python -m standfast --db yard.db --actor sam delivery load 1
python -m standfast --db yard.db delivery note 1
```

Located quantities reconcile to the stock pools by an explicit rule
(serviceable in yards is owned minus damaged, lost, on-hire
outstanding and in-transit between yards); put-away can lag but
never exceed it, and drift is
reported rather than hidden. Loading refuses an overloaded vehicle
with the exact excess, vehicles and drivers cannot be double-booked
across deliveries or the job diary, and transport charges are base
plus per-kilometre plus waiting blocks in integer cents. See
[docs/transport.md](docs/transport.md).

Damaged stock goes through the workshop, and replacement stock comes
from suppliers:

```bash
python -m standfast --db yard.db --actor sam repair-order raise \
    --sku BOARD-225 --quantity 6 --fault "split ends" \
    --source hire --hire-id 1 --priority high --labour-rate 45.00
python -m standfast --db yard.db --actor sam repair-order start 1
python -m standfast --db yard.db --actor sam repair-order complete 1
python -m standfast --db yard.db report repair-vs-replacement
python -m standfast --db yard.db --actor sam supplier add --name TubeCo
python -m standfast --db yard.db --actor sam supplier price 1 \
    --sku TUBE-48 --unit-price 15.00 --lead-days 5
python -m standfast --db yard.db report reorder
python -m standfast --db yard.db maintenance due
```

Repair orders claim units from the damaged pool — the same board
cannot be promised to two repairs, or repaired behind the workshop's
back — and cost their parts and labour, so repair-versus-replace is a
query, not an opinion. Purchase orders snapshot supplier prices,
goods receipts may arrive in part but never over-receive, and reorder
suggestions compare available plus on-order stock against each
component's reorder point. A vehicle past a safety-critical service
due date cannot be planned for a job or delivery. See
[docs/workshop.md](docs/workshop.md) and
[docs/purchasing.md](docs/purchasing.md).

Crew safety is recorded and, where the yard configures it, enforced:

```bash
python -m standfast --db yard.db --actor sam certification-requirement install-standard
python -m standfast --db yard.db --actor sam certification grant \
    --member-id 1 --code WORKING_AT_HEIGHT --issued-on 2026-01-15
python -m standfast --db yard.db certification eligibility \
    --crew-id 1 --job-kind erect --date 2026-02-02
python -m standfast --db yard.db report expiring-certifications
python -m standfast --db yard.db report incident-rate
```

Requirements are data: with none configured every crew is eligible,
and installing the standard matrix turns enforcement on for new and
rescheduled jobs only — existing bookings are grandfathered, and
refusals name every missing or expired card. Permit- and
RAMS-required jobs cannot start without approved cover; RAMS
approval is segregated from the assessor and extreme residual risk
cannot be signed off. Incident rates state their crew-hours
denominator and are null without one. See
[docs/safety.md](docs/safety.md).

Data moves in and out without leaving the yard's control:

```bash
python -m standfast --db yard.db --actor sam export json --output export.json
python -m standfast --db yard.db --actor sam import customers customers.csv --dry-run
python -m standfast --db yard.db --actor sam backup create --output-dir /backups
python -m standfast backup verify /backups/standfast-backup-20261224T090000Z.db
python -m standfast --db yard.db --actor sam stocktake create --yard-id 1 --blind
python -m standfast stocktake variance 1
```

Exports are complete, audited and written `0600`, with spreadsheet
formula guarding on CSV; import covers customers, components and
suppliers with a dry-run report, explicit duplicate handling and
partial-success reporting by row; backups carry a manifest with row
counts and SHA-256 and restore only after verification, to a new
path unless an overwrite is confirmed with a token bound to that
backup and target. Stocktakes snapshot expected quantities, hide
them on blind counts, require a second counter for large variances,
and apply adjustments atomically under segregated approval. See
[docs/data.md](docs/data.md).

Add `--json` before the subcommand for machine-readable output on any
command.

## Docker

```bash
docker build -t standfast .
docker run --rm -v standfast-data:/data standfast init
docker run --rm -v standfast-data:/data standfast health
docker run --rm -v standfast-data:/data -e STANDFAST_ACTOR=sam \
    standfast customer add --name "Acme Builders"
```

The image installs locked dependencies with uv, runs as a non-root user,
and keeps the database on the `/data` volume (`STANDFAST_DB` points
there). The container healthcheck runs `standfast --version`;
`standfast health` reports database and schema status (exit 2 when
unhealthy).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | The command answered successfully |
| 1 | A negative or partial answer (not found, conflict, illegal state) |
| 2 | Unusable input or environment (validation, missing database) |

## Documentation

- [Command reference](docs/commands.md)
- [Reporting and analytics](docs/reporting.md)
- [Documents and settings](docs/documents.md)
- [Design take-off](docs/design.md)
- [Yards and transport](docs/transport.md)
- [Workshop and maintenance](docs/workshop.md)
- [Purchasing and suppliers](docs/purchasing.md)
- [Crew safety](docs/safety.md)
- [Pricing, discounts and hire variations](docs/pricing.md)
- [Notifications](docs/notifications.md)
- [Data: export, import, backup, restore, stocktake](docs/data.md)
- [Demand forecasting](docs/forecasting.md)
- [Framework contracts and call-offs](docs/contracts.md)
- [Fixed assets and depreciation](docs/assets.md)
- [Insurance policies and claims](docs/insurance.md)
- [Subcontractors and cross-hire](docs/subcontractors.md)
- [Dispatch, routes and fuel](docs/dispatch.md)
- [Site operations](docs/sites.md)
- [Budgeting and job costing](docs/budgeting.md)
- [Tenders and bid/no-bid scoring](docs/tenders.md)
- [Kits and tagged units](docs/kits.md)
- [Customer credit scoring](docs/credit.md)
- [Hire-purchase](docs/hire-purchase.md)
- [Waste, carbon and gate](docs/environment.md)
- [Order intake (EDI)](docs/intake.md)
- [KPI snapshots and saved reports](docs/reporting-depth.md)
- [What-if simulation and audit analytics](docs/simulation.md)
- [Stock optimisation](docs/optimisation.md)
- [Inspection checklists](docs/checklists.md)
- [Customer portal packs](docs/portal.md)
- [Scaffold tags](docs/tags.md)
- [Yard capacity planning](docs/capacity.md)
- [Customer disputes](docs/disputes.md)
- [Weather planning](docs/weather.md)
- [Asset disposal lots](docs/disposal.md)
- [Internal quality audits](docs/quality-audits.md)
- [Customer onboarding](docs/onboarding.md)
- [Multi-site programmes](docs/programmes.md)
- [Damage waivers](docs/waivers.md)
- [Design load checks](docs/load-checks.md)
- [Incident investigations](docs/investigations.md)
- [Hire profitability](docs/profitability.md)
- [Approval workflows](docs/approvals.md)
- [Data-quality rules](docs/data-quality.md)
- [Crew rostering](docs/roster.md)
- [Component lifecycle](docs/lifecycle.md)
- [Training competency matrix](docs/competency.md)
- [Yard safety audits](docs/yard-audits.md)
- [Hire extension requests](docs/extensions.md)
- [Pricing experiments](docs/experiments.md)
- [Dismantle planning](docs/dismantle.md)
- [Insurance renewal cases](docs/renewals.md)
- [Customer health score](docs/customer-health.md)
- [Handover certificates](docs/handover.md)
- [Supplier performance](docs/supplier-performance.md)
- [Crew welfare and near misses](docs/welfare.md)
- [Independent design checks](docs/design-checks.md)
- [Yard slotting plans](docs/slotting.md)
- [Architecture](docs/architecture.md)
- [Security](SECURITY.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## Licence

MIT. See [LICENSE](LICENSE).
