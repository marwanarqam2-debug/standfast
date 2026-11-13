# Crew welfare and near misses

A welfare check snapshots one crew member's worked time over a
stated window and derives a fatigue band from exact arithmetic.
It is a record for a human decision, not a medical judgement:
the band says the hours pattern needs looking at, and the
actions raised on the check say what was done about it.
Migration 72.

```bash
standfast welfare check --member-id 1 --as-of 2026-12-27
standfast welfare action-add --check-id 1 --kind rest_day \
    --description "rest before next erection" --owner Pat \
    --due-on 2027-01-05
standfast welfare action-done 1 --evidence "roster updated"
standfast welfare complete 1
standfast near-miss log --occurred-on 2026-12-20 \
    --category falling_object --severity high \
    --description "coupler dropped" --member-id 1
standfast near-miss review 1 --review-notes "tethers issued"
standfast notify welfare-reminders
standfast notify near-miss-reminders
```

## Fatigue arithmetic

- The window ends on `--as-of` (default today) and runs
  `--window-days` back, 1–366 days, default 28. One open check
  per member (`welfare_check_open_exists`); the member must be
  active.
- Worked minutes come from timesheet entries of kind standard,
  overtime, travel and training. Sick and holiday entries are
  not worked time and never count. Overtime and travel are
  also totalled separately; overtime can never exceed worked.
- `weekly_minutes_exact` is the exact fraction
  `worked × 7 / window_days`, reduced, stated as a string so
  no rounding hides in it. `weekly_minutes` is its floor.
  `overtime_share_bp` is floored basis points, and `null` —
  never a fake zero — when nothing was worked.
- Days worked are distinct entry dates inside the window;
  rest days are the rest of the window; the longest streak is
  the longest run of consecutive worked dates.
- Thresholds are settings, snapshotted in effect at check
  time: `welfare.watch_weekly_minutes` (default 2880),
  `welfare.high_weekly_minutes` (default 3600) and
  `welfare.max_streak_days` (default 6).
- The band is `high` when exact weekly minutes reach the high
  threshold, the streak reaches max streak + 3, or a window of
  at least 14 days contains no rest day. It is `watch` when
  weekly minutes reach the watch threshold, the streak exceeds
  the max, or overtime is strictly more than a quarter of
  worked time (exactly a quarter is `ok`). Otherwise `ok`.
  `fatigue_reasons` always names why, including for `ok`.

## Actions and completion

Actions (rest_day, overtime_cap, training, medical_referral,
supervision, other) are raised only on an open check, with an
owner and due date. Marking one done needs evidence and is
segregated from whoever raised it
(`welfare_action_segregated`). Completing the check is
segregated from the checker (`welfare_complete_segregated`)
and is blocked while actions are still open, with the count
named. Cancellation needs a reason and keeps the record.

## Near misses

A near miss records what nearly happened: date, category,
severity, description, optional site/member/welfare-check
links (validated, never assumed), and the immediate action
taken. Review is segregated from the reporter
(`near_miss_review_segregated`); closing — from open or
reviewed — needs notes saying what changed. A serious
(high/critical) near miss still open is counted in the
summary and queued by `notify near-miss-reminders`.

## Reports and wiring

`report welfare-summary` counts checks by status and band,
open high-band checks, overdue actions, open serious near
misses, and active members with no check in 90 days.
Reminders queue open high-band checks and serious open near
misses once per ISO week; nothing is sent anywhere. Export
carries `welfare_checks`, `welfare_actions` and
`near_miss_log`; doctor checks segregation, overtime-within-
worked and no open actions left on a completed check; metrics
count open bands, overdue actions, serious near misses and
unchecked members, with the `welfare_open_high_band` KPI.
API: `welfare.check`, `welfare.list`, `welfare.get`,
`welfare.complete`, `welfare.cancel`, `welfare.action_add`,
`welfare.action_done`, `welfare.action_cancel`,
`welfare.summary`, `near_miss.log`, `near_miss.list`,
`near_miss.get`, `near_miss.review`.
