# Insurance renewal cases

A renewal case is the deliberate path from an expiring policy to
its successor: open a case, record the quotes exactly as offered,
compare them against the expiring cover in exact cents, then
accept one — segregated from whoever opened the case — creating
the successor policy in the same transaction. Declining, lapsing
and cancelling are recorded decisions with a named decider, never
silence. Migration 69.

```bash
standfast renewal expiring --within-days 90
standfast renewal open --policy-id 1 --opened-on 2026-11-01
standfast renewal quote 1 --insurer "Acme Mutual" \
    --policy-number PN-2 --cover-limit 120000.00 --excess 500.00 \
    --premium 1320.00 --valid-from 2027-01-01 --valid-to 2027-12-31
standfast renewal compare 1
standfast --actor jo renewal accept 1 --quote-id 1
standfast report renewal-ageing
standfast report renewal-summary
standfast notify renewal-reminders
standfast document renewal-case 1
```

## Rules

- One open case per policy; a cancelled policy cannot be renewed.
  The case due date is the policy's `valid_to`, snapshotted at
  open.
- A quote must start after the expiring policy ends
  (`renewal_quote_overlap`); overlapping cover is refused, never
  silently trimmed. Cover limit, excess and premium are integer
  cents, excess below the limit.
- Accept is segregated from the opener (`renewal_segregation`,
  exit 1) and atomic: the successor policy is created inside the
  same transaction, so a duplicate-policy refusal rolls the whole
  accept back and the case stays open. Exactly one quote can be
  accepted; decided cases refuse further decisions.
- Lapse can only be recorded on or after the due date
  (`renewal_lapse_early`); decline and cancel need a reason.
- `renewal expiring` lists active policies expiring inside the
  window with neither an open case nor a later same-kind
  successor — the lapse-warning list. Reminders queue open cases
  due within thirty days once per ISO week; nothing is sent
  anywhere.

## Reports and wiring

`renewal-ageing` lists open cases worst first with quote counts;
`renewal-summary` counts cases by status and states premium
movement (exact cents and basis points, `None` when nothing has
been accepted — no movement is not zero movement). Comparison
shows premium, cover and excess deltas and the uncovered gap in
days. Export carries `insurance_renewal_cases` and
`insurance_renewal_quotes`; doctor checks case, quote and
successor coherence; metrics and the `renewal_cases_overdue` KPI
count overdue and due-soon cases. API: `renewal.open`,
`renewal.list`, `renewal.get`, `renewal.quote`, `renewal.compare`,
`renewal.accept`, `renewal.decline`, `renewal.lapse`,
`renewal.cancel`, `renewal.expiring`, `renewal.ageing`,
`renewal.summary`.
