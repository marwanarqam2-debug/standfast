# Yards, locations and transport

Standfast tracks where stock physically sits and how it moves: yards
with bays, racks and quarantine areas, component quantities per
location, and deliveries, collections and inter-yard transfers with
payload-checked loading and proof of delivery.

## Yards and locations

A yard is a depot. A location is a bay, rack or quarantine area inside
it, named by a code (`A1`, `RACK-3`) that is unique within the yard.
A location may state a capacity in units — the most units it may hold
across all components and both condition pools; a capacity of 0 means
no stated limit. Filling a location exactly to capacity is allowed;
one unit over is refused with the exact excess
(`location_capacity_exceeded`, exit 1).

A blocked location (forklift damage, stocktake) refuses put-away but
can be picked from or moved out of — that is how it gets emptied. A
location holding stock cannot be blocked or closed, and a yard with
stock stored or live deliveries booked cannot close.

## Quantity conservation and reconciliation

The stock pools on the component record (owned, damaged, lost,
committed) remain the system of record for *how many* units exist;
locations say *where* the units in a yard sit. They are tied together
by one explicit rule, per component:

- serviceable units expected in yards =
  `stock_total - stock_damaged - stock_lost - on-hire outstanding`.
  Reserved units are still physically in the yard, so they count;
  units out on hire do not.
- damaged units expected in yards = `stock_damaged`.
- lost units are never located.

Located quantities may lag the expectation — stock not yet put away,
or picked for loading, is *unlocated* — but they may never exceed it:
put-away that would locate more units than the rule expects in yards
is refused with the exact numbers (`location_exceeds_stock`). Picks
and moves conserve the located total; a move's destination must have
capacity.

When other operations move the pools — a hire dispatched without
picking, a repair, a write-off — located totals can drift from
expectation. `report reconciliation` names the drift per component
and pool (`reconciled`, `unlocated`, `over_located`); it never
adjusts either side to hide it. `report stock-by-location` shows
what sits where, empty locations included, and
`report pick-list HIRE_ID` allocates a draft or reserved hire's lines
to shelves deterministically (active locations first, then yard name
and location code), reporting any shortfall per line. A pick list
does not reserve locations; the pick itself takes units off the
shelf.

## Deliveries, collections and transfers

A delivery is one vehicle movement:

- **delivery** — yard to hire site, against a reserved hire (lines
  default to the hire lines) or an on-hire hire topping up (lines
  default to what is outstanding).
- **collection** — an on-hire hire back to a yard; lines default to
  the outstanding quantities, linking the trip to the return it
  brings back.
- **transfer** — between two yards, no hire, explicit lines.

A delivery may attach to a diary job (`deliver`/`erect` for a
delivery, `collect`/`dismantle` for a collection) and inherit its
date and window. Explicit lines are validated against the hire: a
delivery cannot carry more than the hire line, a collection no more
than is outstanding.

The driver must be an active crew member with the driver role in an
active crew. Neither vehicle nor driver can be double-booked:
overlapping live deliveries are refused, and so are overlaps with the
job diary for the vehicle and the driver's crew (`vehicle_conflict` /
`driver_conflict` / `crew_conflict`, exit 1). Back-to-back windows
are fine. The delivery's own linked job is not a clash.

## Payload and load planning

Vehicles record a payload in kilograms (the legal load limit) and a
load volume in litres. Component weights are whole grams, so payload
arithmetic is exact: a load at exactly payload fits, one gram over
does not.

Components record a volume in whole litres per unit (0 =
unrecorded, `component add/update --volume-litres`), so load
planning checks both constraints with exact integer arithmetic: a
load exactly at payload or volume fits; one gram or one litre over
does not, and both excesses are reported exactly.

`delivery load-plan ID` reports planned weight and volume, excesses,
and a multi-trip split suggestion (first-fit decreasing by unit
weight, splitting line quantities across trips, respecting both
recorded capacities). Unknowns are flagged, never assumed: an
unrecorded vehicle payload or volume cannot be verified for that
constraint, and components with unrecorded weight or volume make
any "fits" answer provisional. A single unit exceeding a recorded
capacity is named as impossible on that vehicle.

Loading is where limits stop being advice: `delivery load` refuses
an overloaded vehicle (`delivery_overloaded`, exact excess), a
volume-overloaded vehicle (`delivery_volume_exceeded`, exact
excess in litres), and a vehicle with no recorded payload
(`vehicle_payload_unknown`).
A part-load is fine — the loaded weight is checked, not the planned
weight. Vehicle and driver may be assigned or changed at load time,
with the same conflict checks as planning.

## Lifecycle

```
planned -> loaded -> in_transit -> delivered
  |          |           |
  |          +-> planned (unload)
  +----------+-----------+-> failed
  +-> cancelled
```

Only a planned delivery can cancel or reschedule. Dispatch needs a
driver. Completion records proof of delivery — who received it, when,
how much of each line (never more than was loaded), and per-line
condition notes. Failure needs a reason; the charge stands because
the vehicle still made the trip.

For a collection, `delivery complete --record-returns` records the
hire return in the same transaction: delivered quantities come back
as returned units, except `--damaged-line SKU:QTY` quantities, which
come back damaged. Anything short stays outstanding on the hire;
lost units are never invented. Without the flag the collection is
proof of transport only, so transport and returns are never
double-counted by accident.

Completing a delivery does not dispatch the hire, and loading does
not pick from locations: hire dispatch and shelf picks stay explicit
operations, and the reconciliation report shows any gap between
them.

## Transport charges

The charge is base + distance + waiting, in integer cents:

- a flat base charge per trip (default 50.00), including the first
  30 minutes of waiting on site;
- a per-kilometre rate (default 1.50/km) on the recorded distance,
  stored as whole metres and rounded half up to the cent;
- waiting beyond 30 minutes per started 15-minute block (default
  12.50 per block), so 31 and 45 minutes cost the same and 46
  minutes costs two blocks.

Rates are snapshotted onto the delivery when planned, so re-pricing
never rewrites history, and the stored charge always reconciles with
its breakdown. Actual waiting time given at completion or failure
reprices only the waiting component. Distance input is exact decimal
kilometres; a fraction of a metre is refused rather than rounded.

`delivery note ID` prints the note the driver carries — lines,
quantities, weights, charge breakdown and proof of delivery — as
plain text, or structured data with `--json`.

## Transfer orders and the in-transit pool

A `transfer` delivery moves stock on a vehicle; a transfer *order*
(`transfer create/dispatch/receive/variance/cancel/list/show`) is
the stock record of an inter-yard movement, independent of which
truck carries it. Lines name the source shelf
(`--line SKU:LOCATION_ID:QUANTITY[:POOL]`). Draft orders reserve
nothing. Dispatch picks every line from its source location
(all-or-nothing, combined demand per shelf checked) into the
in-transit pool: units located at neither yard, subtracted from
what the reconciliation rule expects yards to hold, so
`report reconciliation` shows them as `in_transit` rather than as
drift.

Receiving shelves units at a destination-yard location in as many
part-receipts as the truck makes (`part_received` until complete);
over-receipt is refused with the exact in-transit quantity. Units
that never arrive are declared variance with a reason
(`transfer variance`): they enter the lost pool (leaving the
damaged pool first for damaged stock), so dispatched = received +
variance + still in transit, always. Only draft orders can be
cancelled; dispatched stock must be received or written off.

`report transfer-ageing` lists orders with stock still in transit
by age bucket and replacement value; `report yard-summary` shows
shelved units/value by pool and transit in/out per yard;
`report fulfilment HIRE_ID` plans how a draft or reserved hire
would be fulfilled across yards (greedy shelf allocation, yards
involved, exact shortfalls, whether a transfer is needed) without
reserving anything.

`transfer fulfil HIRE_ID --to-yard-id ID` turns a fulfilment plan
into draft orders (one per source yard; stock already at the
destination stays put) and refuses whole on any shortfall, so
partial transfers never strand stock. `document transfer-note
ORDER_ID` renders the note the receiving yard signs against, with
received, variance and in-transit columns per line.

Route planning over a day's deliveries — sequencing, vehicle
assignment, driver hours and fuel — is covered in
[dispatch.md](dispatch.md).
