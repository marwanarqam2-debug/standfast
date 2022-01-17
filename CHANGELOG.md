# Changelog

All notable changes to Standfast are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
