# Payroll

Pay runs turn approved timesheets into exact net pay. Gross is the
sum of the timesheet entries' snapshotted costs — payroll never
reprices labour. Deductions come from yard-configured rules,
snapshotted onto each pay line at creation.

**Deductions are configured data, labelled as such everywhere.**
Standfast holds no tax tables and makes no claim that a configured
rule matches any jurisdiction's law. The yard configures what it
deducts; the payslip shows the basis of every deduction.

## Deduction rules

A rule is a percentage of gross in basis points (rounded half-up,
exact) or a flat cent amount, optionally capped per pay line.

```bash
python -m standfast --db yard.db --actor sam payroll deductions-add \
  --code PENSION --name "Pension (configured)" --kind bp --rate-bp 500
python -m standfast --db yard.db --actor sam payroll deductions-add \
  --code UNION --name "Union dues" --kind flat --flat-cents 250
python -m standfast --db yard.db payroll deductions-list
```

## Pay runs

Creating a run gathers approved timesheets whose week starts inside
the period and which are not already in a run, grouped per member.
If configured deductions would exceed a member's gross, the whole
run is refused naming the member — net pay is never clamped at zero
to make the arithmetic look fine. Approval is segregated from
creation. Paying records the method and reference and marks every
linked timesheet paid in the same transaction, so payroll and the
labour reports share one truth. Cancelling an unpaid run frees its
timesheets for a corrected run; the cancelled run stays as the
record of what was not paid. A paid run derives a journal entry
(debit payroll expense, credit wages and deductions payable) on the
next `journal derive`.

```bash
python -m standfast --db yard.db --actor sam payroll create \
  --period-start 2026-01-05 --period-end 2026-01-11 --pay-date 2026-01-15
python -m standfast --db yard.db payroll show 1
python -m standfast --db yard.db --actor jo payroll approve 1
python -m standfast --db yard.db --actor jo payroll pay 1 --reference BACS-1
```

## Payslips and reports

The payslip document shows one member's line exactly as snapshotted,
with each deduction's basis and, once paid, year-to-date totals.
Year-to-date counts paid runs by pay date: money is year-to-date
when it was paid, not when the period fell.

```bash
python -m standfast --db yard.db document payslip 1
python -m standfast --db yard.db report payroll-ytd --year 2026
python -m standfast --db yard.db report payroll-deductions
python -m standfast --db yard.db report payroll-unpaid
python -m standfast --db yard.db report payroll-summary
```

Unpaid runs near their pay date queue an operations reminder
(record only, never sent — see notifications.md).
