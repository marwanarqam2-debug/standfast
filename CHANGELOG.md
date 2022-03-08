# Changelog

All notable changes to Standfast are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Split the quote and design modules at their seams
  (`quote_lifecycle`, `quote_conversion`, `takeoff`, `migrations`)
  so no source
  file exceeds 500 lines. No behaviour change.

## [0.4.0] - 2023-12-24

### Added

- Scaffold design take-off (`design takeoff`): component quantities
  for an independent tied scaffold from facade length, height, bay
  length, lift height, width, boarded lifts, load class
  (light/medium/heavy at 75/200/300 kg/m²) and tie pattern --
  standards, ledgers, transoms, boards, toe boards, guardrails,
  couplers by type, base plates, sole boards, ties and diagonal
  bracing -- plus estimated total weight, imposed load per boarded
  lift and erection/dismantle crew-hours. Formulas and assumptions
  are documented in `docs/design.md`; every result states it is an
  estimating aid, not structural certification. Invalid dimensions
  fail loudly; nothing is clamped.
- Quotes: draft quotes priced by component lines (catalogue rates
  snapshotted) and transport/erection/dismantle/manual lines, sent,
  accepted, rejected or expired under an enforced validity date, and
  converted to a draft hire atomically and once only. Tax rounds half
  up on the subtotal; the deposit is held on top of the total.
  `quote from-design` drafts a quote from a design take-off through a
  configurable item-to-SKU mapping (missing or retired SKUs are all
  named, nothing part-priced is created) and stores the take-off on
  the quote. `quote report` gives acceptance and conversion rates.
- `metrics` command: operational snapshot derived from the live
  records -- hires by status, units out and committed, stock
  utilisation, overdue inspections and invoices, revenue invoiced,
  collected, credited and outstanding, quote funnel, job diary and
  audit volume -- in text and JSON.
- Migration 5 adds quotes and quote lines, preserving existing data.

## [0.3.0] - 2023-12-24

### Added

- Invoicing: draft invoices raised manually or from a hire (hire weeks
  to the actual or expected end, damage and loss at replacement cost,
  deposit applied after tax), issued with a due date from the
  customer's payment terms, and voided only before money moves.
  Stored lifecycle is draft/issued/void; part_paid, paid and overdue
  are derived from totals, payments, credit notes and the due date.
- Tax at a configurable rate in basis points, charged once on the
  subtotal and rounded half up to the cent, so splitting a line never
  changes the tax. A deposit larger than the charges shows as a
  negative total: a refund due, uncapped.
- Payments (partial or full; overpayment refused, never held as
  credit) and credit notes with reasons, neither predating the
  invoice. One live invoice per hire, so damage cannot be charged
  twice.
- Credit control: customer payment terms, unpaid issued invoices
  counting against the credit limit when hires are reserved, a
  customer exposure report (live hire value plus unpaid invoices
  against the limit), ageing buckets, overdue-invoice reporting and
  customer statements with running balances. Customers cannot close
  while invoices are unpaid.
- Migration 4 adds invoices, invoice lines, payments, credit notes
  and customer payment terms, preserving existing data.

## [0.2.0] - 2023-12-24

### Added

- Crews with members and roles, and vehicles with kind, capacity and
  service status; neither can leave service with live jobs booked.
- Job diary — erect, dismantle, inspect, deliver, collect, repair —
  with crew/vehicle double-booking detection, hire-state rules per kind,
  rescheduling, cancellation, and an overdue-jobs report.
- Statutory inspections on the seven-day cycle: next due date set
  automatically, brought forward only with a reason, defects tracked by
  severity, due/overdue reporting including never-inspected hires, and a
  guard preventing hire closure with an open critical defect.
  Completing an inspect job can record the inspection atomically.
- `health` command reporting database, schema and integrity status
  (exit 2 when unhealthy), structured logging to stderr configured by
  `STANDFAST_LOG_FORMAT`/`STANDFAST_LOG_LEVEL`, and `.env.example`.
- Dockerfile with locked dependencies, a non-root user, a `/data`
  volume for the database, and a healthcheck.

## [0.1.0] - 2023-12-24

### Added

- SQLite store with append-only migrations, `BEGIN IMMEDIATE` write
  transactions, `0600` database permissions and an actor audit trail.
- Customers, sites and a component catalogue with derived stock
  availability (owned, damaged, lost and committed pools).
- Hire lifecycle — draft, reserved, on hire, off hired, closed,
  cancelled — with atomic stock reservation, credit-limit checks and
  returns accounting for returned, damaged and lost units.
- Weekly hire billing with a one-week minimum, damage and loss charges
  at replacement cost, and deposit handling, all in integer cents.
- CLI with text and JSON output and a documented exit-code contract
  (0 answered, 1 negative/partial, 2 unusable input).
- Stock, overdue, summary and audit reporting.
