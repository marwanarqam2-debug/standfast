# Architecture

Standfast is a layered, single-process Python application over one SQLite
database file. There is no server and no network surface.

## Layers

```
cli.py          parse arguments -> call a service -> format text or JSON
catalogue.py    customers, sites, components, stock pools
hires.py        hire lifecycle, stock commitment, returns
billing.py      pure money arithmetic (weekly hire, damage, loss, deposit)
reports.py      read-only, set-based reporting queries
store.py        SQLite: migrations, transactions, audit trail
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
- The database file is created `0600`. Foreign keys are always on.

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
