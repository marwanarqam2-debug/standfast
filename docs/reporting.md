# Reporting and analytics

All reporting lives in the `standfast.analytics` package. Reports
derive everything from the tables the write paths maintain — there
are no cached counters to drift — aggregate in SQL with bound
parameters, and keep money in integer cents (JSON) / decimal amounts
(text). Ratios are integer **basis points** (10000 = 100%), computed
half-up from the counts beside them, and every report states its
denominator. Range reports take `--from`/`--to` (default: 1 January
this year to today), are inclusive at both ends, refuse a reversed
or absurdly wide range (exit 2), and fill empty months with zeros
so a series never silently skips a quiet month.

## Revenue

Revenue is recognised when an invoice is **issued**, ex-tax: the
subtotal is revenue, tax is collected for the state, and a deposit
applied is neither. Drafts and voids never count.

| Command | What it answers |
|---|---|
| `report revenue-monthly` | Per month: invoice count, revenue, tax, total, deposits applied |
| `report revenue-customers [--limit N]` | Revenue per customer, largest first, with share of the range in basis points; `--limit` keeps the top N (shares stay of the whole range) |
| `report revenue-categories` | Line revenue by component category; transport/manual lines report under their kind. Sums to subtotal revenue |
| `report cash-collection` | Per month: invoiced totals, payments collected, credit notes, algebraic outstanding at month end, collection ratio (can exceed 100% in a catch-up month) |

Cash outstanding is the ledger balance (issued totals minus payments
and credits to date, refund-due netting included) — deliberately
different from credit exposure, which counts only positive balances.

## Utilisation

A hire occupies its units from `start_date` up to but not including
its end (actual end once back, otherwise expected end) — the same
half-open interval billing uses. Draft/cancelled hires occupy
nothing.

| Command | What it answers |
|---|---|
| `report utilisation-series` | Units out and active hires per day (max 366 days), against current serviceable stock |
| `report fleet-utilisation` | Per component and category: unit-days, average units out, utilisation = unit-days / (serviceable stock × days) |
| `report crew-utilisation [--minutes-per-day N]` | Booked diary minutes per crew vs weekday capacity (default 480 min/day) |
| `report vehicle-utilisation [--minutes-per-day N]` | Booked minutes per vehicle: diary jobs plus delivery windows, plus delivered distance |

Serviceable stock is owned minus damaged minus lost, as it stands
now; the reports say so, because historical stock levels are not
recorded.

## Commercial

| Command | What it answers |
|---|---|
| `report profitability` | Per component: hire/damage/loss revenue vs completed repair cost, margin over repair (not profit — no erection labour, transport or overhead), serviceable replacement value |
| `report quote-funnel` | Quote outcomes by sent month (cohort): sent, ever-accepted, converted, rejected, expired, still open, quoted/converted value, acceptance and conversion basis points |
| `report overdue-trends` | At each month end: overdue hires/units and overdue invoices/balance, derived from dated records (payments/credits counted only if dated by then) |
| `report stock-value` | Stock at replacement cost: owned/serviceable/damaged/lost/on-hire values, located value by pool, and per-location value |

## Operational reports

The pre-existing reports live in the same package
(`analytics.core`, `analytics.purchasing`, `analytics.workshop`,
`analytics.yard`, `analytics.safety`, `analytics.maintenance`,
`analytics.metrics`): stock and low stock, hire summary, customer
credit exposure, audit trail, reorder suggestions, supplier
performance, purchase-order ageing, repair queue/turnaround/
repair-vs-replacement, yard reconciliation, stock by location, pick
lists, expiring certifications, incident rates, maintenance due and
the `metrics` snapshot. See [commands.md](commands.md) for the full
list.
