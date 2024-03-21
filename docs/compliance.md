# Compliance calendar

One calendar for everything that expires: insurance policies, crew
certifications, maintenance schedules, statutory inspections and
manual policy reviews. Obligations are rows with a kind (closed
list: `insurance`, `certification`, `maintenance`, `inspection`,
`policy_review`), an owner, a due date, an optional recurrence in
months and a warning window in days.

## Manual obligations

```bash
python -m standfast --db yard.db --actor sam compliance add \
  --kind policy_review --title "Annual safety policy review" \
  --owner sam --due-on 2027-01-15 --recurrence-months 12
python -m standfast --db yard.db compliance list --owner sam
python -m standfast --db yard.db compliance show 1
```

Completing a recurring obligation records the completion and
spawns the next occurrence due one recurrence after the *due*
date, not the completion date, so a late completion does not drift
the cycle. Month arithmetic clamps to the month end (31 January
plus one month is 28 February). Cancelling requires a reason.
Every mutation is audited with the actor.

## Derived obligations

`compliance sync` projects current expiries from the rest of the
system into the calendar: active insurance policies (due at
`valid_to`), unrevoked crew certifications that have not been
renewed, active maintenance schedules with a next-due date, and
the latest statutory inspection of each on-hire hire. Sync is
idempotent: a moved expiry updates the obligation in place, a
vanished source retires its open obligation with the reason
recorded, and a completed or cancelled derived obligation is
never resurrected. Owner edits survive re-sync; new derived
obligations take `--owner` (default `ops`).

## Reports and reminders

State is derived from the due date: `overdue`, `due_soon` (inside
the warning window), `open`, `completed` or `cancelled`, always
relative to `--as-of` (default today).

```bash
python -m standfast --db yard.db compliance calendar
python -m standfast --db yard.db report compliance-owners
python -m standfast --db yard.db report compliance-kinds
python -m standfast --db yard.db report compliance-months --months 6
```

The months report fills empty months with zeros and carries
overdue obligations into the first month. The notification
generator queues a `compliance_due` reminder for every open
obligation inside its warning window, once per due date;
reminders are recorded in the outbox only — nothing is sent
externally (see `docs/notifications.md`). The `doctor` command
checks that derived obligations still point at real source rows
and that recurrence chains are intact. Obligations export with
the rest of the data (`compliance_obligations` entity).
