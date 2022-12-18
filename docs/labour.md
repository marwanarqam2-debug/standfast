# Labour: timesheets, leave, planner and boards

Crew members carry an hourly rate in integer cents and an overtime
multiplier in basis points (15000 = time-and-a-half). Set them when
adding a member or later:

```bash
standfast crew member-add 1 --name "Jo Mercer" --role supervisor --hourly-rate 24.00
standfast crew member-rate 1 --hourly-rate 25.00
standfast crew members
```

A rate of zero means "not recorded": timesheet entries for that
member are refused (`member_rate_not_recorded`) rather than costed
at nothing.

## Timesheets

One sheet per member per Monday-starting week. A non-Monday week
start is refused naming the Monday, never silently corrected.

```bash
standfast timesheet create --member-id 1 --week-start 2026-12-21
standfast timesheet add-entry 1 --date 2026-12-21 --minutes 540
standfast timesheet add-entry 1 --date 2026-12-22 --minutes 480 --job-id 3
standfast timesheet submit 1
standfast --actor pat timesheet approve 1
standfast timesheet payroll --week-start 2026-12-21 --out payroll.csv
standfast --actor pat timesheet pay 1
```

Entry kinds are `standard`, `overtime`, `travel`, `training`,
`sick` and `holiday`. The costing rules are exact:

- The first 480 worked minutes in a day (standard, travel and
  training count) are paid at the hourly rate; worked minutes
  beyond that are auto-classified as overtime at the multiplier.
  An entry straddling the threshold is split into two rows so each
  row's kind and cost are exact. Explicit `overtime` entries are
  paid at the multiplier regardless of the threshold.
- `sick` and `holiday` are paid at the standard rate, capped at
  480 minutes a day between them, and do not count toward the
  overtime threshold.
- Caps refuse, never clamp: at most 960 recorded minutes in a day
  and 3600 in the week.
- Every entry snapshots the member's rate and multiplier, rounded
  half up to whole cents. A later pay rise never reprices history.
- An entry linked to a job must fall on the job's scheduled date
  and cannot exceed the job's diary duration for that member.
  Unlinked worked time on a day the member's crew had a job is
  allowed (yard work happens) but returned with a warning naming
  the job.

Lifecycle is `draft -> submitted -> approved -> paid`, with
rejection (reason required) returning the sheet to an editable
state. The approver or rejecter cannot be the submitter —
segregation of duties, enforced in the service and the schema.
Entries only change while draft or rejected, and an empty sheet
cannot be submitted. Marking paid records that payroll ran; no
money moves in Standfast.

The payroll export contains approved (not yet paid) sheets for the
week as CSV with minutes by kind and exact cost per member. Text
cells are formula-guarded, and `--out` writes atomically with
`0600` permissions, refusing to overwrite unless asked.

## Labour reports

Only approved and paid sheets count as cost — draft and submitted
sheets are claims, not agreed labour — in every report, so the
numbers reconcile:

```bash
standfast report labour-cost --group-by customer
standfast report labour-cost --group-by week --from 2026-12-01 --to 2026-12-31
standfast report design-variance --hire-id 1
```

`labour-cost` groups by job, hire, customer, week or member;
entries with no job land in an explicit `(unassigned)` bucket so
group totals always sum to the report total. `design-variance`
compares actual crew minutes on erect/dismantle jobs against the
design take-off estimate stored on the quote that converted into
the hire, in minutes and basis points; jobs with no design
estimate report a null estimate rather than disappearing.

## Leave and availability

```bash
standfast leave request --member-id 1 --kind holiday --from 2026-12-28 --to 2027-01-01
standfast --actor pat leave approve 1
standfast availability add --member-id 1 --date 2026-12-21 --reason dentist \
    --start 10:00 --end 11:00
standfast availability calendar --crew-id 1 --week-start 2026-12-21
```

Leave requests cannot overlap a pending or approved record for the
same member, and the decider cannot be the requester. Approving
leave that clashes with jobs already in the diary reports the
clashing jobs instead of cancelling them — existing bookings are
grandfathered. Availability exceptions block a whole day, or the
overlapping part of it when start/end times are given.

Approved leave and exceptions block the diary: scheduling or
rescheduling a job for a crew with a member away is refused naming
every unavailable member (`crew_member_unavailable`), and a driver
on leave cannot be planned onto a delivery (`driver_unavailable`).
Pending leave does not block.

## Planner and boards

```bash
standfast planner slot --kind erect --duration-minutes 240 \
    --from 2026-12-21 --to 2026-12-31 --crew-size 3 --vehicle-id 1
standfast planner suggest-crews --kind erect --date 2026-12-21 \
    --start 08:00 --end 12:00 --min-members 3
standfast board day --date 2026-12-21
standfast board week --week-start 2026-12-21
```

The planner writes nothing. It replays the same checks scheduling
itself uses — diary overlaps, delivery promises, certification
eligibility, approved leave and exceptions, safety-critical
vehicle maintenance — over candidate windows stepping every 30
minutes inside the working day (default 07:00–17:00), and returns
the earliest window that passes, or every distinct blocker per
day. Without `--crew-id`, at least one crew of `--crew-size` must
be suggestible; suggested crews are ranked least-booked-this-week
first, and rejected crews carry every reason.

The day board composes jobs, deliveries, inspections due, permits
expiring within seven days, maintenance due, who is away, and
transfers still in transit, for one date; the week board is seven
day boards from a Monday with week totals. Each section is exactly
what its own report returns.

Overtime threshold and the daily/weekly caps are typed settings
(`labour.overtime_threshold_minutes`, `labour.daily_cap_minutes`,
`labour.weekly_cap_minutes`); entries already recorded keep their
snapshotted classification. `timesheet crew-week` opens a crew's
draft sheets together, reporting skips. `report hire-margin`
compares issued-invoice revenue (ex-tax, deposits excluded) with
approved labour on the hire's jobs; `report leave-balance` counts
approved days per member/kind clipped to the year, pending apart.
Availability exceptions cannot overlap. `notify ops-reminders`
queues internal reminders for stale timesheets and transfers in
transit over a week, to the company email setting.

## Yard transfers

See [transport.md](transport.md) for transfer orders between yards
and the in-transit pool.
