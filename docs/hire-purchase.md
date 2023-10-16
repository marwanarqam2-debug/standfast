# Hire-purchase (rent-to-own)

A hire-purchase agreement sells pooled components to a customer over
monthly instalments: deposit up front, the financed balance
amortised at a stated annual rate, ownership transferring when the
schedule is paid in full. While an agreement is active or
defaulted its units are committed stock in the availability view
(`hp_committed`), so they cannot be promised to a hire as well.

## Lifecycle

`draft -> active -> completed | settled`, with `defaulted` as an
explicit arrears state and `repossessed` / `cancelled` as exits.

- **Draft**: lines and terms editable; the schedule is previewed and
  rebuilt on every line change. Unit price defaults to the
  component's replacement cost unless stated.
- **Activate**: requires the deposit paid in full, an active
  customer, and enough owned available stock for every line,
  checked inside the write transaction. If the deposit covers the
  cash price, ownership transfers immediately.
- **Payments**: deposit payments only before activation; instalment
  payments allocate oldest instalment first. Overpayment is refused
  with the exact remaining amount, never held as credit. The
  payment that clears the schedule completes the agreement and
  writes the units out of owned stock in the same transaction.
- **Default / reinstate**: an active agreement in arrears beyond an
  optional grace period can be marked defaulted (reason required);
  reinstatement needs arrears fully cleared. The last default date
  and reason stay on the record.
- **Early settlement**: the settlement figure is arrears (due
  instalments, interest included — that interest is earned) plus
  the principal of instalments not yet due. The rebate is the
  unearned interest of future instalments. No partial-month
  interest accrues between due dates. `settlement-quote` shows the
  figure without changing anything; `settle` records the payment,
  rebates, and transfers ownership. If no rebate remains (every
  instalment already due) settlement is recorded as completion.
- **Repossession**: only from `defaulted`. Units return to the
  pool; units recorded damaged (`--damaged SKU:QTY`) go to the
  damaged pool. Payments made stay made.
- **Cancel**: draft only, reason required. Any deposit taken is
  refund-due; the payment rows remain as the record.

## Amortisation arithmetic

Money is integer cents. The monthly rate is the annual basis points
divided by 120000 as an exact fraction; the level payment is the
annuity formula evaluated exactly and rounded half-up to a cent.
Each month's interest is the opening balance times the monthly
rate, half-up; principal is the rest of the payment. The final
instalment absorbs every rounding remainder, so principal sums to
the financed amount and the closing balance is exactly zero. A
term/rate combination whose payment would not cover the first
month's interest is refused. Due dates are one calendar month
after the start, then monthly, clamped to month length from the
start date (31 January start: 28 February, then 31 March).

## Commands and reports

`hire-purchase create/list/show/add-line/remove-line/activate/
cancel/pay/default/reinstate/settlement-quote/settle/repossess`,
reports `hp-arrears` (oldest first, with ageing buckets),
`hp-portfolio`, `hp-exposure`, `hp-due`, the `hp-statement`
document, and `notify hp-reminders` (monthly arrears chase,
record only). See the command reference for exact flags.
