# Workshop and maintenance

Damaged stock is not a write-off until the workshop says so. Repair
orders claim units from the damaged pool, cost the parts and labour
spent on them, and either return them to serviceable stock or scrap
them with a reason. Maintenance schedules track vehicle and equipment
services, and safety-critical vehicle services block planning once
overdue.

## Repair orders

```bash
standfast --db yard.db --actor sam repair-order raise \
    --sku BOARD-225 --quantity 6 --fault "split ends" \
    --source hire --hire-id 1 --priority high --labour-rate 45.00 \
    --from-location-id 3
standfast --db yard.db --actor sam repair-order start 1
standfast --db yard.db --actor sam repair-order add-part 1 --sku PIN-01 --quantity 6
standfast --db yard.db --actor sam repair-order labour 1 --minutes 90
standfast --db yard.db --actor sam repair-order complete 1 --to-location-id 1
standfast --db yard.db report repair-queue
```

Raising an order (`RO-000001`, …) claims that many units of the
component's damaged pool. The pool itself does not move while the
order is open — the units are still damaged, just spoken for — so
open orders allocate against the pool: the same damaged board cannot
be promised to two repairs (`repair_exceeds_damaged`), and a direct
`component repair` cannot bypass units an open order claims
(`repair_claimed_by_workshop`). The fault description is required;
the source is `stock` (default), `hire` (the component must be on
that hire) or `inspection`, and provenance is checked, not just
recorded.

With `--from-location-id` the units are taken off that quarantine
shelf into the workshop: located damaged falls, the pool does not,
and the yard reconciliation shows the difference as unlocated —
which is exactly where they are. Raising from a bay or rack is
refused; damaged units live in quarantine until repaired.

Lifecycle: `queued → in_progress → completed` (outcome `repaired`)
or `scrapped` (outcome `scrapped`, reason required), with
`awaiting_parts` as a parking state off `in_progress` and
cancellation from any open state. An order awaiting parts cannot
complete — resume it first. Scrapping is allowed from the queue:
inspection may condemn a board before work starts. Cancelling
releases the claim on the pool and returns units to their quarantine
shelf when it is still usable with capacity; otherwise they stay
unlocated damaged stock for the next put-away, and the result says
which happened (`returned_to_location`). Priorities are `low`,
`normal`, `high` and `urgent`, and can be changed while open.

## Costing: parts and labour

Parts are consumed from serviceable stock (`repair-order add-part`):
availability must cover the quantity, so committed, damaged and lost
units cannot be cannibalised (`part_exceeds_available`). Owned stock
falls by what is consumed and shelved units come off their locations
greedily (yard name, then code), so located quantities keep
reconciling. Unit cost defaults to the part's replacement cost and
can be overridden with the price actually paid; adding the same part
again merges only at the same cost. `remove-part` returns an unused
part to owned stock, unlocated.

Labour is minutes at an hourly rate (`--labour-rate` at raise,
`repair-order labour --minutes N` to log, optionally repricing the
rate for all minutes on the order). Cost rounds half up to the cent:
`(minutes × rate + 30) ÷ 60`. The order's stored labour, parts and
total costs always reconcile, in integer cents.

## Completing and scrapping

Completion is atomic with the stock pools. Repaired units leave the
damaged pool — the same update a direct repair makes — and become
available. Units raised from quarantine land serviceable at
`--to-location-id`, or back on the quarantine shelf by default, with
capacity and reconciliation checked in the same transaction; if the
destination cannot take them, nothing moves. Orders raised without
a location repair in place: shelved damaged units become shelved
serviceable units where they sit. Final labour can be added with
`--labour-minutes`.

Scrapping writes the units off owned and damaged stock together, so
availability is unchanged — scrapped boards were never available —
and audits the write-off with its reason. Shelved damaged units come
off their shelves.

## Workshop reports

- `report repair-queue [--as-of DATE]` — open orders in the order
  the workshop should take them: urgent, high, normal, low; oldest
  first within a priority; age in days from the raised date.
  Awaiting-parts orders stay in the queue with their status shown.
- `report repair-turnaround [--from DATE] [--to DATE]` — finished
  repairs, raised to completed in days (same-day is 0), repaired and
  scrapped separately: count, units, average, median, fastest,
  slowest and total cost, overall and per component.
- `report repair-vs-replacement [--only-exceeds] [--finished-only]`
  — each order's cost per unit against the component's replacement
  cost. At or over replacement is `exceeds_replacement`, 75% or more
  is `marginal`, below that `economic`; a component with no
  replacement cost recorded is `unknown`, never guessed. Open orders
  show cost so far, so an order heading over replacement can be
  stopped early. Worst ratio first.

## Maintenance schedules

```bash
standfast --db yard.db --actor sam maintenance add --service mot \
    --vehicle-id 1 --safety-critical --interval-days 365 \
    --last-done 2025-02-01
standfast --db yard.db --actor sam maintenance add \
    --service "thorough examination" --equipment "Forklift FL-2" \
    --interval-days 182 --next-due 2026-01-15
standfast --db yard.db maintenance due
standfast --db yard.db --actor sam maintenance service 1 \
    --date 2026-01-25 --performed-by "City Garage" \
    --odometer-km 81200 --cost 54.85
```

A schedule is one asset — a vehicle, or a named piece of equipment
such as a forklift, optionally at a yard — needing one kind of
service every so many days and/or kilometres (kilometres are
vehicle-only). Next due defaults from last-done plus the interval;
with neither given the clock starts today, or at the vehicle's
current odometer. One active schedule per asset and service kind: a
second MOT schedule for the same truck is a data error.

Recording a service (`maintenance service`) resets next due from
when it was actually done, not from when it was due: servicing late
does not shorten the next interval and servicing early does not bank
the spare days. A kilometre schedule needs the odometer reading,
readings never go backwards, the vehicle's odometer advances to the
reading, and a service date in the future is refused. Cost and
performer are recorded; `maintenance show` and `maintenance records`
give the history.

`maintenance due [--as-of DATE] [--within-days N] [--within-km N]
[--all]` lists overdue and soon-due services, overdue first with
safety-critical ahead of routine at the same urgency.

## The safety-critical planning block

A vehicle may not be planned for a job or delivery on a date after a
safety-critical service falls due, nor at all once its odometer has
reached a safety-critical kilometre limit
(`vehicle_maintenance_overdue`, exit 1). The check runs inside the
planning transaction for job scheduling and rescheduling, and for
delivery planning, rescheduling and loading. Boundaries are
deliberate: a service due *on* a date may still be done that day, so
planning that day is allowed and the day after is not; a kilometre
limit is reached, not passed, so planning at the limit is already
too late. Non-safety-critical services never block; they only appear
in the due report. What counts as safety-critical is the operator's
definition, flagged on the schedule — MOT and brake inspection are
the obvious candidates.
