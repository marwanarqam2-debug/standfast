# Multi-site programmes

A programme groups one customer's phases across sites into a
single plan: each phase has a planned start and a duration in
days (the planned end is always derived, never typed twice),
optional site, and optional links to the hire or job executing
it. Dependencies between phases form a directed acyclic graph —
an edge that would close a cycle is refused — and the critical
path is exact calendar arithmetic.

```sh
standfast programme create --customer-id 1 --title "North depot rollout" \
  --starts-on 2027-01-04 --target-end-on 2027-03-31
standfast programme phase-add 1 --name "Erect bay 1" \
  --planned-start-on 2027-01-04 --duration-days 5 --site-id 1
standfast programme phase-add 1 --name "Erect bay 2" \
  --planned-start-on 2027-01-11 --duration-days 5
standfast programme depend 2 --depends-on-phase-id 1 --lag-days 2
standfast programme activate 1
standfast programme critical-path 1
standfast programme slippage --as-of 2027-01-20
```

## Lifecycle

Programmes move `draft → active → completed` (or `cancelled`
with a reason). Activation needs at least one live phase;
completion is refused while any phase is still planned or in
progress, so a programme cannot report complete over open work.
Phases move `planned → in_progress → completed` (or
`cancelled`); only planned phases can be rescheduled, and
actual dates cannot run backwards.

Phase links are coherence-checked: the executing hire must
belong to the programme's customer (and site, where both name
one), and a job must not contradict customer or site. A
cancelled job cannot execute a phase.

## Dependencies and the critical path

Dependencies are finish-to-start with an optional lag: a phase
cannot start until each predecessor finishes, plus lag days.
The critical path reports, per live phase, earliest and latest
start/finish, total float in days, and whether the phase is
critical (zero float), plus the earliest project finish and
slack to the target end date. Cancelled phases leave the graph.

Earliest start is the later of the planned start and every
predecessor's earliest finish + 1 + lag, so a dependency can
push a phase beyond its planned dates — that push is the point
of the report.

## Slippage

`programme slippage` (also `report programme-slippage`)
forecasts every live programme: a started phase forecasts its
planned end shifted by its start delay, an unstarted phase
whose planned start has passed forecasts from today, and a
completed phase is its actual end. Programme forecast is the
latest phase forecast; slippage is forecast minus target,
signed — negative means ahead. A programme with no live phases
forecasts `null`, never a fake date. Late open phases are
listed with exact days late, and `notify programme-reminders`
queues a weekly reminder per late phase (record only; nothing
is sent).
