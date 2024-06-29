# Architecture

Standfast is a layered, single-process Python application over one SQLite
database file. The only network surfaces are opt-in and explicit: the
local API server and webhook dispatch, both operator-invoked.

## Layers

```
cli.py          parse, dispatch via the registry, format text or JSON
cli_system.py   init, health, core reports, audit commands
cli_args.py     shared optional-date argument parsing
cli_core.py     customer, site, component, stock and hire commands
cli_ops.py      crew, vehicle, job and inspection commands
cli_invoicing.py invoice, payment, ageing, exposure, statement commands
cli_quotes.py   quote and metrics commands
cli_design.py   design take-offs (all kinds) and saved designs
cli_yards.py    yard, location, component-location and yard report commands
cli_deliveries.py delivery planning and lifecycle commands
cli_purchasing.py supplier, purchase order and receipt commands
cli_workshop.py repair order and workshop report commands
cli_maintenance.py maintenance schedule and service commands
cli_certifications.py certification types, requirements, cards, training
cli_permits.py  permit and risk-assessment commands
cli_incidents.py incident, corrective-action and safety report commands
cli_data.py     export and import commands
cli_backup.py   backup, verify, restore and restore-token commands
cli_stocktake.py stocktake count, recount, variance and approval commands
cli_settings.py settings get/set/list commands
cli_analytics.py analytics report commands
cli_documents.py document render/save commands
cli_pricing.py  price list, discount, bulk-adjust, margin commands
cli_notifications.py template, outbox, generator commands
cli_labour.py   timesheet, leave, availability, labour report commands
cli_planner.py  planner slot/suggest and day/week board commands
cli_transfers.py transfer order and yard report commands
cli_forecasting.py forecast and stock-out risk commands
cli_contracts.py contract, rebate and call-off commands
cli_assets.py   asset register and depreciation commands
cli_insurance.py policy, claim and cover report commands
cli_subcontractors.py firm, work order and sub-invoice commands
cli_cross_hire.py cross-hire order and report commands
cli_dispatch.py grid, route and fuel commands
cli_sites.py    induction, access, toolbox, diary, weather, snag commands
cli_budgets.py  budget, costing and variance/margin report commands
cli_tenders.py  tender, checklist and pipeline report commands
cli_registry.py the command-group table the parser registers/dispatches
cli_format.py   text/JSON output formatting
catalogue.py    customers and sites (re-exports components)
components.py   component catalogue and stock pools
hires.py        hire lifecycle and stock commitment
hire_returns.py hire returns accounting (returned/damaged/lost)
invoicing.py    invoice lifecycle: draft, issue, void, derived status
hire_invoicing.py translating a hire into invoice lines
payments.py     payments and credit notes against issued invoices
receivables.py  balances, ageing, overdue invoices, statements
billing.py      pure money arithmetic (weekly hire, damage, loss, tax)
design.py       facade spec validation and component count formulas
design_geometry.py shared dimension parsing and geometry rules
design_assembly.py one take-off assembly for every design kind
design_structures.py birdcage, stair tower and loading bay take-offs
design_special.py cantilever (ballast) and chimney saddle take-offs
design_kinds.py kind registry: compute any take-off from a spec
designs.py      saved designs: revision, compare, traceability
takeoff.py      facade take-off shape over the shared assembly
doctor.py       deep consistency checks beyond health
quotes.py       quote creation, lines and pricing
quote_lifecycle.py quote send/accept/reject/expire transitions
quote_conversion.py conversion to hires and the funnel report
quote_design.py design take-off items mapped to catalogue SKUs
yards.py        yards and bay/rack/quarantine locations with capacity
yard_stock.py   put-away, pick and move under quantity conservation
deliveries.py   delivery, collection and transfer planning
delivery_conflicts.py vehicle/driver double-booking across diary and trips
delivery_load.py payload+volume assessment and multi-trip splits
delivery_lifecycle.py load, unload, dispatch, proof of delivery
delivery_amendments.py reschedule, fail, cancel
delivery_note.py delivery note structured data (rendering: documents)
transport_charges.py base + distance + waiting charge arithmetic
suppliers.py    suppliers and per-component price lists
purchasing.py   purchase order drafting, sending, cancelling
goods_receipts.py partial receipts, over-receipt refusal, put-away
workshop.py     repair orders claiming the damaged pool
workshop_costing.py parts consumption and labour costing
workshop_completion.py complete-as-repaired and scrap write-off
maintenance.py  service schedules, records, safety-critical block
certification_types.py card types and job-kind/role requirements
certifications.py crew cards: grant, renew, revoke, derived status
eligibility.py  crew eligibility for a job kind on a date, named gaps
training.py     training records and refresher expiry
permits.py      permits to work and the permit start guard
risk_assessments.py RAMS hazard scoring, segregated approval, start guard
incidents.py    incidents and corrective actions
job_checks.py   diary availability/overlap checks shared with deliveries
schema_v7.py    migration 7 (workshop, purchasing, maintenance)
schema_v8.py    migration 8 (certification, permits, RAMS, incidents)
schema_v9.py    migration 9 (stocktakes and count lines)
export_registry.py export entity/column/nesting registry (the contract)
data_export.py  JSON/CSV export rendering and formula guard
import_fields.py import field specs, CSV/JSON parsing and coercion
data_import.py  import engine: one transaction, savepoint per row
backup.py       online backup with manifest, verification, restore token
restore.py      verified restore, overwrite guard and safety copy
stocktake.py    stocktake creation, snapshot, count sheet, recording
stocktake_lifecycle.py submit, recount thresholds, cancellation
stocktake_approval.py variance valuation and segregated atomic approval
analytics/      all reporting: core, metrics, purchasing, workshop,
                yard, safety, maintenance, revenue, utilisation,
                commercial (profitability/funnel/overdue/stock value)
documents/      document structure/rendering/numbering + builders
pricing.py      price lists, items, customer pricing, history
pricing_resolve.py duration discounts and the rate resolution order
pricing_reports.py bulk rate adjustment, margin/payback report
hire_variations.py hire extension, line variation, early credit
notification_templates.py template defaults, rendering, admin
notifications.py outbox lifecycle, contact preferences
notification_generators.py dunning and due-reminder generators
customers.py    customer lookup, one home (breaks catalogue cycle)
schema_early.py migrations 1-6, verbatim
schema_v11.py   migration 11 (pricing, component volume)
schema_v12.py   migration 12 (notification templates, outbox)
schema_v13.py   migration 13 (labour, leave, availability, transfers)
timesheets.py   weekly sheets, overtime auto-split, caps, costing
timesheet_lifecycle.py segregated submit/approve/reject/pay
labour_reports.py labour cost, design variance, payroll CSV export
leave.py        leave records, availability exceptions, calendars
planner.py      earliest slot and crew suggestion with blockers
board.py        day/week boards composing existing read models
transfers.py    transfer orders and the in-transit pool
transfer_reports.py transfer ageing, yard summary, fulfilment plan
settings.py     typed settings registry, company profile, defaults
forecast_math.py exact rational forecast arithmetic (level/trend/seasonal)
forecasting.py  weekly units-out demand history and component forecasts
forecast_reports.py stock-out risk, purchase recommendations, backtest
stock_position.py one home for position + best supplier (reorder/forecast)
contracts.py    framework contracts, rebate tiers, live predicate
contract_reports.py spend, commitment pace, expiry, rebate accrual/credit
call_offs.py    call-off orders fulfilled into contract hires
depreciation.py schedule arithmetic, exact cent allocation
assets.py       asset register, monthly run, disposal, capitalisation
asset_reports.py book value, register CSV, depreciation outlook, disposals
insurance.py    policies: derived state, renewal, cancellation guard
insurance_claims.py claims lifecycle, excess and settlement caps
insurance_reports.py expiry, cover adequacy, claims ratio
subcontractors.py firm register, insurance/certification gates
subcontractor_work.py work orders, segregated completion sign-off
subcontractor_invoices.py three-way match, approval, payment
subcontractor_reports.py spend by firm, expiry watch
cross_hire.py   borrowed kit lifecycle, return caps, conservation
cross_hire_reports.py margin vs hire revenue, overdue, exposure
routing.py      grid distances, nearest-neighbour + 2-opt ordering
dispatch_planning.py route sequencing, load/window/hours estimates
dispatch.py     route lifecycle: confirm/complete/cancel/replan
dispatch_optimise.py exact vehicle assignment, board, driver hours
fuel.py         fuel log, full-tank consumption, cost per km
site_ops.py     site inductions, expiry, opt-in scheduling gate
site_access.py  keys/fobs/passes register, issue/return/lost
site_talks.py   toolbox talks and site diary
site_snags.py   weather delays and the snagging list
documents/customer_pack.py per-customer data pack document
schema_v17.py   migration 17 (insurance policies and claims)
schema_v18.py   migration 18 (subcontractors, work orders, invoices)
schema_v19.py   migration 19 (cross-hire, availability view rebuild)
schema_v20.py   migration 20 (grid, routes, fuel, site operations)
budgets.py      budget lifecycle, lines, yard cost-centre shares
budget_reports.py actuals by category, variance, forecast, allocations
job_costing.py  cost estimates vs actual elements, hire margin report
tenders.py      tender lifecycle, bid/no-bid checklist scoring
tender_reports.py pipeline, deadlines, win/loss analysis
tender_conversion.py tender to draft quote, once only
schema_v21.py   migration 21 (budgets, allocations, cost estimates)
schema_v22.py   migration 22 (tenders, checklist items)
kits.py         kit recipes, items, duplicate
kit_apply.py    explode kits onto hires/quotes, price preview, usage
kit_reports.py  kit availability, pick lists, return completeness
tagged_units.py tagged units, scan transitions, pool conservation
tagged_reports.py missing/stale/labels, pool reconciliation
credit.py       payment-behaviour score, snapshots, watchlist, advisory
cli_kits.py     kit commands and kit reports
cli_tagged.py   tag commands and tagged reports
cli_credit.py   credit commands and watchlist report
hire_purchase.py agreements, lines, derived balances
hire_purchase_math.py exact amortisation and settlement rebate
hire_purchase_lifecycle.py activation, payments, default, settle, repossess
hire_purchase_reports.py arrears, portfolio, exposure, dues
cli_hp.py       hire-purchase commands and reports
waste.py        waste streams and consignments
environment_reports.py diversion and carbon-estimate reports
cli_environment.py waste/carbon commands and reports
gate.py         yard gate entry/exit, on-site, induction advisory
gate_reports.py overstays and gate summary
cli_gate.py     gate commands and reports
dates.py        calendar arithmetic (clamping add-months, periods, datetimes)
schema_v26.py   migration 26 (hire-purchase; hp_committed view)
schema_v27.py   migration 27 (waste streams and consignments)
schema_v28.py   migration 28 (yard gate movements)
intake_parse.py strict CSV/JSON order-file parsing, whole error lists
intake.py       intake import, customer resolution, duplicates, dry run
intake_accept.py accept into draft hire/quote, reject, batch accept
intake_reports.py intake summary rates and pending ageing
cli_intake.py   intake commands and reports
kpi.py          KPI registry and per-day snapshot capture
kpi_reports.py  KPI trend, thresholds and alerts
cli_kpi.py      KPI commands and reports
report_builder.py allowlisted report spec validation, versioned CRUD
report_run.py   bound-parameter report runs, text/CSV/JSON rendering
cli_report_builder.py report-builder commands
api.py          JSON-RPC dispatch over domain services (closed registry)
api_server.py   stdlib HTTP shell: loopback, token auth, body limits
cli_api.py      api methods/serve commands
webhooks.py     subscriptions, closed event types, secret references
webhook_sync.py audit trail -> outbox events, exactly once
webhook_dispatch.py signed delivery, backoff, dead-letter
webhook_reports.py delivery health and dead letters
cli_webhooks.py webhook commands and delivery report
training_courses.py course catalogue and session scheduling
training_bookings.py capacity, waitlist promotion, clash checks
training_completion.py atomic results, records, explicit card grants
training_matrix.py member x required-card states, expiry forecast
cli_training.py training records, courses, sessions, matrix commands
schema_v32.py   migration 32 (webhook subscriptions, events, attempts)
schema_v33.py   migration 33 (training courses, sessions, bookings)
schema_v34.py   migration 34 (compliance obligations, design kinds)
compliance.py   obligation lifecycle and recurrence
compliance_derived.py  expiry projection into the calendar
compliance_reports.py  calendar, owner/kind/month reports
design_temporary.py    temporary roof and propping take-offs
schema_v35.py   migration 35 (chart of accounts, journal, periods)
accounts.py     chart of accounts, standard install, system keys
journal.py      balanced posting core, manual entries
journal_derive.py derivation scan: invoices, payments, credit notes
journal_derive_assets.py derivation: hire-purchase, depreciation, pay runs
journal_periods.py month locking with segregated unlock
journal_reports.py trial balance, ledger, summary, CSV export
cli_journal.py  journal commands and accounting reports
schema_v36.py   migration 36 (deduction rules, pay runs, lines)
deductions.py   configured deduction rules, exact amounts
payroll.py      pay run creation from approved timesheets
payroll_lifecycle.py segregated approve, pay, cancel
payroll_reports.py year-to-date, deduction totals, unpaid ageing
cli_payroll.py  payroll commands and reports
documents/payslip.py payslip document from a pay-run line
schema_v37.py   migration 37 (erection plans and steps)
erection.py     plans, weighted steps, exact progress
erection_lifecycle.py sequence gating, hold-point sign-off
erection_reports.py progress, delays, outstanding hold points
cli_erection.py erection commands and reports
doctor_finance.py doctor checks for journal/payroll/erection
schema_v38.py   migration 38 (test regimes, batch tests, quarantine pool)
testing.py      regimes, batch tests, atomic quarantine moves
testing_reports.py due/overdue, quarantine, summary reports
cli_testing.py  testing commands and reports
documents/test_certificate.py batch test certificate document
schema_v39.py   migration 39 (vehicle inspections, defects, licences)
fleet.py        inspections, defects, licences, scheduling gates
fleet_reports.py vehicle cost, licence, defect, inspection-age reports
cli_fleet.py    fleet commands and reports
schema_v40.py   migration 40 (service requests with SLA)
requests.py     request workflow, SLA freeze, conversion to job/extension
request_reports.py ageing buckets and SLA attainment
cli_requests.py request commands and reports
doctor_operations.py doctor checks for testing/fleet/requests
schema_v29.py   migration 29 (intake batches/orders/lines)
schema_v30.py   migration 30 (KPI snapshots, values, thresholds)
schema_v31.py   migration 31 (report definitions and history)
schema_v23.py   migration 23 (kits, items, applications)
schema_v24.py   migration 24 (tagged units, scan events)
schema_v25.py   migration 25 (credit score snapshots)
references.py   one reference allocator (SF-/INV-/FC-...), allowlisted
schema_v14.py   migration 14 (contracts, tiers, call-offs, accruals)
schema_v15.py   migration 15 (assets, depreciation entries)
files.py        atomic 0600 file writing shared by exports/documents
schema_v10.py   migration 10 (settings, document sequences)
store.py        SQLite: transactions, audit trail
migrations.py   append-only schema migration history
money.py        integer cents; exact Decimal parsing at the edge
validate.py     loud input validation (never clamp, default or skip)
errors.py       typed errors with stable codes and exit statuses
```

Rules live in the service layer, never in the CLI. The CLI is thin enough
that every behaviour is testable without a terminal, and every CLI command
is also covered end-to-end through the real entry point.

## Data and invariants

- Money is integer cents everywhere. Text amounts are parsed with
  `Decimal`; a fractional cent is refused, not rounded.
- Availability is derived in SQL (`component_availability` view) from the
  four stock pools — owned, damaged, lost, committed — so it cannot drift
  from the hire lines that explain it.
- Reserving a hire re-checks every line against availability inside one
  `BEGIN IMMEDIATE` transaction. Two terminals cannot both promise the
  last boards.
- Every mutation writes an audit row naming the actor, in the same
  transaction as the change. There is no write path that skips the audit.
- Migrations are append-only and contiguity-checked. A database newer
  than the code is refused with a typed error.
- Invoice status is derived, not stored beyond draft/issued/void:
  part_paid, paid and overdue follow from totals, payments, credit
  notes and the due date. Tax rounds half up on the subtotal, the
  deposit applies after tax, overpayment is refused, and unpaid
  invoices count against the credit limit at reservation time.
- The database file is created `0600`. Foreign keys are always on.
- Quotes price a hire before it exists: component lines snapshot
  catalogue rates, manual lines carry transport and labour, tax
  rounds half up on the subtotal and the deposit sits on top of the
  total. Acceptance after `valid_until` is refused, and conversion
  to a draft hire is atomic and once-only. A quote drafted from a
  design take-off stores the take-off, so priced lines trace back
  to the dimensions that produced them. The take-off itself is an
  estimating aid, not structural certification (see design.md).
- Metrics are derived on every run from the operational tables;
  there are no cached counters to drift.
- Located stock reconciles to the pools by one explicit rule:
  serviceable expected in yards is owned minus damaged minus lost
  minus on-hire outstanding, damaged expected is the damaged pool,
  and lost units are never located. Put-away may lag expectation
  (unlocated stock) but never exceed it; drift from other operations
  is reported, never hidden (see transport.md).
- Repair orders allocate against the damaged pool without moving it:
  open orders claim units, direct repair cannot bypass a claim, and
  completion or scrap moves the pools atomically with any shelved
  quantities. Parts consume serviceable stock only; labour and parts
  costs reconcile on the order in integer cents (see workshop.md).
- Purchase order lines snapshot supplier prices; goods receipts
  increase owned stock in the same transaction as the receipt, may
  fulfil an order in part, and refuse over-receipt exactly. Reorder
  position is available plus on-order against the reorder point
  (see purchasing.md).
- A vehicle past a safety-critical maintenance due date (or at its
  kilometre limit) cannot be planned for a job or delivery; the
  check runs inside the planning transaction.
- Certification requirements are configured data: with none defined
  every crew is eligible, and installing the standard matrix turns
  enforcement on for new and rescheduled jobs only. Existing
  bookings are grandfathered, card status is derived from dates
  (calendar-month expiry, day before the anniversary), and refusals
  name every gap (see safety.md).
- Permit- and RAMS-required jobs cannot start without approved
  cover referencing the job or its hire on the scheduled date.
  RAMS approval is segregated from the assessor in the service and
  the schema, and extreme residual risk cannot be approved.
  Incident rates state their crew-hours denominator and are null
  without one.
- Exports are complete and deterministic (fixed entity/column
  registry, id order, counts in the envelope), audited, and written
  `0600`; CSV text a spreadsheet would execute is formula-guarded.
  Import is narrow (customers, components, suppliers), refuses
  unknown fields, and runs one transaction with a savepoint per row:
  row failures are reported partial with exit 1, a crash rolls back
  the whole file, and a dry run is the same code rolled back.
- Backups are online-API copies with a manifest (schema version, row
  counts, SHA-256); verification checks integrity, foreign keys and
  the manifest. Restore verifies before and after, lands on a new
  path by default, and overwriting needs a token bound to the backup
  hash and target plus a pre-restore safety copy.
- A stocktake snapshots expected located quantities; blind counts
  hide them until review, large variances need a recount by a second
  counter, and approval -- never by a counter or the submitter --
  applies location and pool adjustments atomically, refusing a stale
  snapshot rather than erasing movements (see data.md).
- Batch test failures move units into the quarantine pool in the
  same transaction as the test record; quarantined units are
  subtracted from availability, yard reconciliation and stocktake
  floors, and only a passing retest returns them (see testing.md).
- An open critical vehicle defect takes the vehicle out of service
  (derived, never a stored flag) and blocks job/delivery
  scheduling; driver licence enforcement is opt-in — grandfathered
  until the first licence record exists, then category- and
  date-checked at scheduling (see fleet.md).
- A service request freezes its SLA due date at creation and
  converts exactly once, to a scheduled job or a hire extension
  variation, keeping the link to its outcome (see requests.md).
- A vehicle or driver cannot be promised to overlapping deliveries
  or diary jobs; loading refuses overload to the gram and vehicles
  with no recorded payload. Transport charges are integer cents
  (base + per-kilometre + waiting blocks) with rates snapshotted at
  planning, and a collection can record the hire return in the same
  transaction as proof of delivery.

## Errors and exit codes

Every deliberate failure is a `StandfastError` with a stable `code`.
Exit `0` means answered, `1` a negative or partial answer (not found,
conflict, illegal state), `2` unusable input or environment. Scripts
should branch on the code, not the message.

## Testing

The pytest suite covers the pure arithmetic, the services against a real
temporary database, the CLI end-to-end (text, JSON and exit codes), and a
tracked-tree hygiene guard. CI runs lint, format check, strict mypy,
dependency audit, and the suite with a coverage floor across Python
3.10–3.12.
