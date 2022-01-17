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

Exit codes: `0` answered, `1` negative or partial answer (not found,
conflict, illegal state), `2` unusable input or environment.

## Setup

| Command | Purpose |
|---|---|
| `init` | Create the database and apply migrations (idempotent) |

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

## Reports and audit

| Command | Purpose |
|---|---|
| `report overdue [--as-of DATE]` | On-hire hires past their expected end, most overdue first |
| `report summary` | Hire counts by status and units currently out |
| `audit list [--entity-type TYPE] [--entity-id ID] [--limit N]` | Most recent audit entries, newest first |
