# Insurance policies and claims

Standfast records the cover the yard has bought and the claims made
against it. It does not sell insurance and it does not decide
claims; it keeps the arithmetic exact and the expiry dates visible
before cover lapses.

```bash
standfast policy create --kind plant --insurer "Acme Mutual" \
    --policy-number PN-1 --cover-limit 100000.00 --excess 500.00 \
    --premium 1200.00 --valid-from 2026-01-01 --valid-to 2026-12-31
standfast claim notify --policy-id 1 --occurred 2026-03-01 \
    --notified 2026-03-04 --description "tubes crushed" --amount 4000.00
standfast claim assess 1
standfast claim settle 1 --settled-on 2026-04-01 --amount 3500.00
standfast report policy-expiry --within-days 30
standfast report claims-ratio --year 2026
standfast notify policy-reminders
```

## Policies

Kinds are `public_liability`, `employers_liability`, `plant` and
`vehicle`. Cover limit, excess and premium are integer cents; the
excess must stay below the limit. A policy's state is derived from
its dates — `pending`, `active`, `expired`, `cancelled` — so a
policy valid to 2026-12-31 covers that day and no later one, with
no stored status to forget to update.

The same insurer and policy number cannot cover overlapping
periods. Renewal (`policy renew`) creates the next period as a new
row, carrying limit, excess and premium unless overridden, so the
old period stays of record for its claims. Cancelling needs a
reason and is refused while claims are still open.

## Claims

A claim is `notified`, then `assessed`, then `settled` or
`rejected`, then `closed`. It may link the incident, hire or job
that caused it. The loss must fall inside the policy period: a
claim for a date outside cover is refused, because recording it
would flatter the claims ratio.

Settlement arithmetic is exact. The excess applied defaults to the
policy excess capped at the amount claimed (a small loss is all
excess), and the insurer can pay at most the lesser of the amount
claimed and the cover limit, less the excess. Settling above that
is refused with the cap stated.

## Cover checks and reports

- `report cover-check --kind plant --value AMOUNT` answers whether
  a value is covered on a date, naming the best policy in force or
  the shortfall. No policy in force is reported as exactly that.
- `report hire-cover HIRE_ID` values the kit still out on a hire at
  replacement cost against plant cover; `report job-cover JOB_ID`
  does the same for the hire behind a job.
- `report policy-expiry` lists policies expiring within the window
  plus lapsed kinds; the day board shows the same warnings and
  `doctor` flags any kind that lapsed without a renewal in force.
- `report claims-ratio --year YYYY` gives settled claims as basis
  points of premium per kind, with open claims alongside. The ratio
  is null when premium is zero: a ratio against nothing is unknown,
  not zero.
- `notify policy-reminders` queues internal reminders at 90, 30
  and 7 days before expiry, plus one lapsed reminder per kind left
  without cover. Like every generator it is idempotent and records
  only — nothing is sent externally.
