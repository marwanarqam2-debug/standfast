# Crew rostering

Rostering (migration 59) plans who works which shift pattern on
which day, and checks the plan against rest rules, jobs and
leave before it is published.

## Patterns and periods

A shift pattern has a unique uppercase code, a same-day start
and end (end after start) and break minutes; working minutes
are derived, never stored twice. Patterns are retired, not
deleted. A roster period spans at most 92 days and moves
draft -> published -> archived. Publishing is segregated from
the creator (enforced in the service and the schema) and a
published period is immutable through the service.

## Assignments and rotations

Each member has at most one assignment per day: either work with
a pattern or a rest day, never both and never neither. The date
must fall inside the period, the member must be active and the
pattern active; a duplicate day is refused (remove, then
reassign). `roster rotation` fills a repeating work/rest cycle
atomically -- a clash or an out-of-period day leaves nothing
half-applied.

## Rest rules, conflicts and fairness

`roster validate` checks the settings
`roster.max_consecutive_days`, `roster.min_rest_days_per_week`
(rolling fully-stated seven-day windows only) and the labour
weekly cap in minutes. Unassigned days are reported as gaps:
they break consecutive runs and count as neither work nor rest.
Publishing refuses while violations exist, and refuses an empty
period.

`roster conflicts` compares the roster with jobs (through crew
membership) and approved leave: rest-day jobs, jobs outside the
shift window, unrostered jobs on published periods, and leave
overlapping a work assignment. Only members rostered in the
period are considered.

`roster fairness` reports per-member work, rest and weekend
days and working minutes, with each member's share and deviation
from the mean in basis points computed exactly (fractions,
rounded half-up); empty periods report nulls, not zeroes dressed
as fairness.
