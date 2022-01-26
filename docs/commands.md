# Command reference

Global options come before the subcommand:

```
standfast [--db PATH] [--actor NAME] [--json] <command> ...
```

- `--db` — database path (default `standfast.db`, or `$STANDFAST_DB`).
- `--actor` — who is making changes (or `$STANDFAST_ACTOR`). Required for
  every mutation; recorded in the audit trail.
- `--json` — machine-readable output. Errors are emitted as
  `{"error": {"code": ..., "message": ...}}` on stderr.

Environment variables (see `.env.example`): `STANDFAST_DB`,
`STANDFAST_ACTOR`, `STANDFAST_LOG_FORMAT` (`text` or `json`) and
`STANDFAST_LOG_LEVEL` (default `WARNING`; `INFO` records every command,
completed or failed, with its actor). Logs go to stderr, so `--json` stdout stays
clean; argument values are never logged.

Exit codes: `0` answered, `1` negative or partial answer (not found,
conflict, illegal state), `2` unusable input or environment.

## Setup

| Command | Purpose |
|---|---|
| `init` | Create the database and apply migrations (idempotent) |
| `health` | Database, schema-version and integrity status; exit 0 when healthy, 2 otherwise |

## Customers and sites

| Command | Purpose |
|---|---|
| `customer add --name NAME [--contact-name N] [--email E] [--phone P] [--address A] [--credit-limit AMOUNT]` | Add a customer. A credit limit of `0` means no limit is set |
| `customer list [--status active\|on_hold\|closed]` | List customers |
| `customer show ID` | Show one customer |
| `customer status ID active\|on_hold\|closed` | Change status; closing is refused while hires are live |
| `site add --customer-id ID --name NAME [--address A] [--access-notes N]` | Add a delivery site |
| `site list [--customer-id ID]` | List sites |

## Components and stock

| Command | Purpose |
|---|---|
| `component add --sku SKU --name NAME --category CATEGORY [--stock N] [--weekly-rate AMOUNT] [--replacement-cost AMOUNT] [--weight-grams N] [--description D]` | Add a stocked component. Categories: tube, coupler, board, fitting, ladder, access, protection, other |
| `component list [--category CATEGORY]` | List components with committed and available quantities |
| `component show SKU` | Show one component |
| `component adjust SKU --delta N --reason TEXT` | Receive stock (positive) or write it off (negative); a write-off cannot go below committed, damaged or lost units |
| `component repair SKU --quantity N` | Return damaged units to the available pool |
| `stock list` | All components with availability |
| `stock low [--threshold N]` | Components at or below an availability threshold |

Availability is derived, never stored:
`available = stock_total - stock_damaged - stock_lost - committed`,
where *committed* is the outstanding quantity on reserved and on-hire
contracts.

## Hires

| Command | Purpose |
|---|---|
| `hire create --customer-id ID --start DATE --expected-end DATE [--site-id ID] [--deposit AMOUNT] [--notes TEXT]` | Create a draft hire (reference `SF-000001`, …) |
| `hire add-line ID --sku SKU --quantity N [--weekly-rate AMOUNT]` | Add or increase a line (draft or reserved; reserved checks availability immediately) |
| `hire remove-line ID --sku SKU` | Remove a line (draft only) |
| `hire show ID` | Hire with lines and outstanding quantities |
| `hire list [--status STATUS] [--customer-id ID]` | List hires |
| `hire quote ID` | Weekly hire total for the expected period, plus deposit |
| `hire reserve ID` | Commit stock for every line, atomically; also checks customer status and credit limit |
| `hire dispatch ID` | Reserved stock leaves the yard |
| `hire return ID --sku SKU [--returned N] [--damaged N] [--lost N] [--date DATE]` | Account for units; damaged/lost are charged at replacement cost and move into those stock pools. The hire becomes `off_hired` when every line is fully accounted for |
| `hire cancel ID` | Cancel a draft or reserved hire, releasing committed stock |
| `hire close ID` | Close an off-hired hire |

Hire billing is weekly with a one-week minimum. Chargeable days run from
the start date up to but not including the end date, so Monday to Monday
is exactly one week and eight days bills two.

## Crews and vehicles

| Command | Purpose |
|---|---|
| `crew add --name NAME [--member NAME:ROLE]... [--notes TEXT]` | Add a crew. Roles: supervisor, advanced, scaffolder, labourer, driver |
| `crew list [--status active\|inactive]` | List crews with member counts |
| `vehicle add --registration REG [--kind truck\|flatbed\|van\|pickup\|other] [--capacity-kg N] [--notes TEXT]` | Add a vehicle (registration stored upper-case) |
| `vehicle list [--status active\|maintenance\|retired]` | List vehicles |

## Jobs

| Command | Purpose |
|---|---|
| `job schedule --kind KIND --date DATE --start HH:MM --end HH:MM [--hire-id ID] [--customer-id ID] [--site-id ID] [--crew-id ID] [--vehicle-id ID] [--notes TEXT]` | Book a job (reference `JOB-000001`, …). Kinds: erect, dismantle, inspect, deliver, collect, repair |
| `job list [--from DATE] [--to DATE] [--crew-id ID] [--vehicle-id ID] [--status STATUS] [--kind KIND] [--hire-id ID]` | The diary, in date and start-time order |
| `job show ID` | Show one job |
| `job reschedule ID --date DATE --start HH:MM --end HH:MM [--crew-id ID] [--vehicle-id ID]` | Move a scheduled job; conflicts are re-checked |
| `job start ID` | Scheduled → in progress |
| `job complete ID [--inspection-result pass\|fail\|advisory] [--defect SEVERITY:TEXT]... [--inspected-on DATE] [--next-due DATE] [--override-reason TEXT]` | In progress → completed. Inspect jobs may record the inspection here, atomically |
| `job cancel ID [--reason TEXT]` | Cancel a scheduled or in-progress job, freeing its slot |

A crew or vehicle cannot be double-booked: overlapping jobs on the same
date for the same crew or vehicle are refused (`crew_conflict` /
`vehicle_conflict`, exit 1); back-to-back jobs are fine. Job kinds are
checked against the hire state — erect needs a reserved or on-hire hire,
dismantle an on-hire or off-hired one, inspect an on-hire one — and
nothing can be booked against a cancelled or closed hire. When a hire is
given, its customer and site are filled in from the hire.

## Inspections

| Command | Purpose |
|---|---|
| `inspection record --hire-id ID --date DATE --result pass\|fail\|advisory [--defect SEVERITY:TEXT]... [--next-due DATE] [--override-reason TEXT] [--notes TEXT]` | Record a statutory inspection of an on-hire hire. Severities: minor, major, critical |
| `inspection list --hire-id ID` | Full inspection history with defects, oldest first |
| `inspection due [--as-of DATE] [--within-days N]` | On-hire hires whose next inspection is due or overdue |

The next inspection is due seven days after the last one. `--next-due`
may bring it forward (for example after a failure) with an
`--override-reason`, but never beyond the seven-day statutory maximum.
A fail must record at least one defect, and a pass cannot carry a major
or critical defect. A hire that has never been inspected is due from its
start date. A hire cannot close while a critical defect is open.

## Reports and audit

| Command | Purpose |
|---|---|
| `report overdue [--as-of DATE]` | On-hire hires past their expected end, most overdue first |
| `report jobs-overdue [--as-of DATE]` | Live jobs past their scheduled date, most overdue first |
| `report summary` | Hire counts by status and units currently out |
| `audit list [--entity-type TYPE] [--entity-id ID] [--limit N]` | Most recent audit entries, newest first |
