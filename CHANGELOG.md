# Changelog

All notable changes to Standfast are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
