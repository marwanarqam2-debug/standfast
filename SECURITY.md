# Security

## Model

Standfast is a local, single-user-at-a-time tool. The database file is the
system of record and is created with `0600` permissions. There is no
network listener, no account system and no telemetry; nothing leaves the
machine.

## Actors and the audit trail

Every mutation requires a named actor (`--actor` or `$STANDFAST_ACTOR`)
and is recorded in the audit trail in the same transaction as the change.
This is **attribution, not authentication**: anyone who can run the CLI
against the database file can claim any actor name. Protect the file with
operating-system permissions, and treat actor names as a record of who
said they did something, not proof.

## Input handling

- All SQL values are bound parameters; identifiers never come from input.
- Money is parsed exactly with `Decimal`; fractional cents are refused.
- Invalid input fails with a typed error and exit code 2. Nothing is
  silently clamped, corrected or skipped.

## Reporting a problem

Open an issue on the project repository, or contact the maintainer named
in `pyproject.toml`. Please do not include real customer data or database
files in a report.
