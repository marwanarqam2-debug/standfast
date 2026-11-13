# Architecture

Standfast is a layered, single-process Python application over one SQLite
database file. The only network surfaces are opt-in and explicit: the
local API server and webhook dispatch, both operator-invoked.

## Layers

Standfast is organised by dependency direction, not by a module
catalogue (the catalogue rotted: every round added modules and the
list here lagged behind; `ls src/standfast` is always current, and
each module's docstring states its seam). The layers, outermost
first:

- **Entry points** -- `cli.py` parses and dispatches through the
  registry in `cli_registry.py`; each `cli_<group>.py` is data
  (command specs plus a handler table built with `cli_args.bind`),
  not logic. `api.py`/`api_server.py` expose the same services as
  a closed JSON-RPC registry over a loopback HTTP shell.
- **Domain services** -- one module per aggregate or workflow
  (hires, invoicing, kits, tenders, payroll, ...), split at real
  seams into lifecycle/report companions when a module approaches
  the 500-line cap. Rules live here, never in the CLI: the CLI is
  thin enough that every behaviour is testable without a terminal,
  and every command is also covered end-to-end through the real
  entry point.
- **Read models** -- `analytics/` (metrics and reports),
  `documents/` (rendering and numbering), `board.py`, and the
  `*_reports.py` companions derive everything from the operational
  tables at read time; there are no cached counters to drift.
- **Shared mechanics** -- `validate.py` (loud input validation,
  lifecycle status guards), `money.py` (integer cents, exact
  Decimal parsing at the edge), `dates.py`, `references.py` (one
  reference allocator), `files.py` (atomic 0600 writes),
  `errors.py` (typed errors, stable codes, exit statuses),
  `csv_table.py` (one strict CSV table parser for every import
  file: header vocabulary stays with the caller).
- **Persistence** -- `store.py` (transactions, audit trail,
  fetch helpers) over `migrations.py`, the append-only index of
  `schema_early.py` (migrations 1-6) and `schema_v<N>.py` files.
  SQL values are always bound parameters; identifiers come only
  from closed registries (export entities, report-builder
  allowlists), never from input.

Cross-cutting registries keep the wiring declarative: export
entities (`export_registry.py`), notification templates and
reminder specs, KPI definitions, settings, doctor checks, and
the API method table are each one spec table plus one engine, so
adding a row is a data change, not a new code path.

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
  Audit analytics read that trail back: actor activity, entity
  heatmap, segregation findings and dormancy are derived reports,
  never stored counters.
- What-if simulation reads forecasting, stock positions and
  catalogue rates and writes only its own scenario/run tables.
  A run cannot mutate live data, and its stored result carries
  the projection label and assumptions the doctor verifies.
- Stock optimisation reads demand history and stock positions
  with exact rational statistics; applying a run writes draft
  purchase orders through the ordinary purchasing service in one
  transaction, exactly once. Checklist completion writes the
  ordinary statutory inspection and its defects, so existing
  guards see no special case. Portal pack generation is record
  only: a document, a manifest hash and a log entry, never a
  send. Notification generators declare reminder items and one
  runner owns recipient handling, dedupe tallying and the
  transaction for internal and customer reminders alike.
- Scaffold tag colours are derived from the inspection record at
  assessment time and stored with their reasons and history; the
  job-start gate reads the stored colour, so reassessment is the
  only way a red tag clears. Capacity plans store their projected
  lines so the doctor can recompute them, and applying one writes
  ordinary draft transfers. Disputes resolve through the ordinary
  credit-note path, and the dunning generator consults live
  disputes before queueing, counting what it paused.
- Weather risk is derived at read time from hand-entered records
  and configured thresholds; unknown weather is reported as
  unknown, never assumed safe, and postponement suggestions skip
  unforecast dates. Subcontractor framework rates carry validity
  windows with overlaps refused, capacity is a stated comparison
  against issued work, and the scorecard is documented exact
  arithmetic with null legs where data is missing. Disposal lots
  move no stock until segregated award, which disposes assets
  through the register and deducts component stock atomically;
  the journal derives only from settled lots.
- Quality audits stage schedule, fieldwork and closure so the
  completer cannot close their own audit, and findings close
  only over verified corrective actions. Onboarding keeps the
  prospect outside the customer register until segregated
  approval, then activation creates customer and first site in
  the case's own transaction.
- Programmes keep phases, dependencies and actuals in one plan:
  the dependency graph is acyclic by construction (cycle edges
  refused at insert), so the critical path is exact calendar
  arithmetic and slippage forecasts state their rules. Damage
  waivers snapshot terms and hire value at attach; claim splits
  are exact and journal derivation posts premium and offset.
  Load checks snapshot inputs and derived figures as exact
  decimals and carry the estimating-aid disclaimer on every
  surface -- they are not structural certification.
- Approval chains snapshot the amount or basis points being
  approved and decide steps strictly in order under segregation;
  applying a chain writes through the ordinary customer fields
  exactly once, and the purchase-order send gate reads the latest
  approved chain inside the send transaction. Data-quality rules
  name checks from a closed catalogue (never arbitrary SQL); a
  run stores its violations with severity snapshots in one
  transaction. Roster periods publish segregated and immutable,
  rest-rule validation reads settings inside its transaction,
  and fairness shares are exact fractions, null when empty.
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

- Component lifecycle events are the planning record and never move
  stock pools; age, remaining-life and replacement forecasts derive
  from the chronological event history, with unrecorded lines
  reported as unrecorded rather than aged by guesswork (see
  lifecycle.md). Contract profitability reuses the per-hire cost
  stack and subtracts only frozen rebate accruals inside the
  window; unaccrued rebate previews sit beside the margin, never
  inside it (see profitability.md).
- Competency requirements are opt-in configured data like
  certification requirements: no matrix, no gaps. Assessments are
  append-only and the latest per member/course is the held level,
  so gap, expiry and booking-suggestion reports all derive from
  the same latest-assessment selection; suggestions land as draft
  training sessions, never confirmed dates (see competency.md).
  Yard audits freeze their score at completion (pass over pass
  plus fail, not-applicable excluded) and segregate action
  verification from completer and auditor in service and schema
  (see yard-audits.md). Rates everywhere share one basis-points
  rule in `money.py`: half-up, `null` over no base, with capacity
  utilisation flooring deliberately at its call sites.
- Portal access grants are permission records, not a served
  portal: pack generation under a grant intersects sections and
  logs allowed and denied access alike, with denials committed
  as evidence even when generation refuses (see
  portal-access.md). Telematics pings are exact scaled integers
  (microdegrees, tenths of km/h) checked for plausibility
  against both neighbours before they land; journeys and idling
  derive from stored pings only (see telematics.md). Design
  library templates freeze a finalised spec and instantiate by
  recomputing a new draft from merged overrides, with every use
  traced (see design.md).
- Hire extension requests snapshot the current end, snapshotted
  weekly total, extra chargeable weeks and the re-resolved current
  rate at ask time; approval is segregated from recording and
  re-runs stock (outstanding against the physical fleet) and
  credit (quoted to the requested end plus unpaid balances)
  rechecks, and applying re-runs both and refuses a stale end, so
  the approved date is applied exactly once or not at all (see
  extensions.md). Lifecycle transitions share one
  guard-update-audit-reread helper with closed identifier
  allowlists and an in-transaction guard for transition-specific
  rules; the store's row and lifecycle helpers live in their own
  modules under the size cap, re-exported from `store`.
- Pricing experiments assign customers by a stated salted hash
  and reprice nobody until a segregated adopt conclusion is
  explicitly applied exactly once; dismantle plans snapshot
  outstanding components at creation and share the sequenced-step
  core with erection, so strike sequences reverse erection
  weights exactly and recovery variance is measured against the
  snapshot (see experiments.md and dismantle.md).
- Renewal cases make insurance renewal a recorded, segregated
  decision: quotes must start after expiry and acceptance creates
  the successor policy in the same transaction, so a refusal
  leaves the case open. Customer health is an exact-fraction
  score (payment, utilisation, disputes, tenure at stated
  weights) renormalised over present components, with daily
  snapshots (see renewals.md and customer-health.md).
- Handover certificates are gated at issue on the derived tag
  colour and the latest inspection, snapshot both, and expire
  with the inspection cycle; expiry is derived, never swept.
  Supplier performance is derived live from orders, receipts,
  rejects and prices as exact fractions, with missing legs
  renormalised out rather than assumed; review cases snapshot
  the score and record a segregated judgement that by itself
  changes no prices and blocks no orders (see handover.md and
  supplier-performance.md).
- Welfare checks snapshot worked time from timesheets and
  derive a fatigue band from exact fractions against stated
  settings thresholds; completion and action settlement are
  segregated, and near misses get segregated review.
  Design checks name an independent checker (never the
  designer), derive the verdict from open findings, and never
  accept a critical finding. Slotting plans derive exact
  pick frequency from the audit trail and suggest yard-to-yard
  transfers covering shortfalls within stated location
  headroom; applying is segregated and creates draft
  transfers only (see welfare.md, design-checks.md and
  slotting.md).
- The availability view has one definition
  (`schema_views.availability_view`) parameterised by which pools
  exist at each migration, so migrations 19, 26 and 38 cannot drift
  apart; hash-pinned tests keep the generated SQL byte-identical
  to the migrations as originally shipped.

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
