# Customer credit scoring

Standfast scores each customer from their own payment behaviour with
the firm — no external bureau, no invented data. The score is
0–1000, five documented components, exact rational arithmetic, each
component rounded half-up to whole points and bounded by construction
(never clamped after the fact):

| Component | Points | Rule |
|---|---|---|
| Timeliness | 400 | Settled invoices' average days paid after the due date; on time scores 400, sixty days late on average scores 0. Issued but never settled scores a neutral 200 (unproven). |
| Overdue frequency | 200 | Share of issued invoices ever overdue (settled late, or open past due). |
| Utilisation | 200 | Outstanding against the credit limit; unused scores 200, at or over the limit 0. No limit set scores a neutral 100 — the operator has not expressed a view. |
| Tenure | 100 | Two years as a customer scores the full 100. |
| Volume | 100 | Twelve settled invoices score the full 100. |

Bands: **strong** ≥ 800, **good** ≥ 650, **watch** ≥ 500, **poor**
below. A customer with no issued invoices has no score
(`insufficient_history`) rather than a flattering invented one.

The recommended limit is the average monthly invoicing over the last
180 days times a band factor (strong ×3, good ×2, watch ×1, poor
×½). With no recent invoicing the current limit stands.

## Commands

- `credit score CUSTOMER_ID [--as-of DATE]` — score now, with every
  component and the averages behind it.
- `credit snapshot CUSTOMER_ID [--as-of DATE]` — persist a snapshot.
  Snapshots freeze the component points, band and recommended limit
  so a later argument about why credit was refused can be answered
  from the record, not from recollection.
- `credit snapshot-all [--as-of DATE]` — snapshot every active
  customer: the monthly credit review run.
- `credit history CUSTOMER_ID` / `credit trend CUSTOMER_ID` —
  snapshot history, trend with score movement between snapshots.
- `credit apply-recommended CUSTOMER_ID [--as-of DATE]` — set the
  limit to the recommended one, audited with old/new values and the
  score behind it; a snapshot is taken in the same run. Refused on
  insufficient history: no evidence, no change.
- `report credit-watchlist [--as-of DATE]` — customers to watch:
  score below `credit.watch_score` (default 600), overdue now, or
  utilisation over 90% of limit, reasons named.
- `notify credit-reminders [--as-of DATE]` — queue watchlist
  reminders to the company email, once per customer per month
  (record only; nothing is sent externally).

## Reserving hires

Reserving a hire computes the score as of the hire start date. A
watch or poor band attaches a `credit_advisory` to the result and
the audit record — a warning, not a block. Setting
`credit.block_poor_score` to 1 makes a poor band refuse the
reservation outright (`credit_score_poor`). The ordinary credit-limit
check (hire value plus unpaid balances against the limit) is
unchanged and always applies.
