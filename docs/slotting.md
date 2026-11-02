# Yard slotting plans

A slotting plan answers "what keeps being picked at this yard
that we do not hold enough of here?" from exact pick history,
and turns the answer into draft transfer orders from yards
that hold the stock. It suggests; a second person applies.
Migration 72.

```bash
standfast slotting frequency --yard-id 1
standfast slotting plan --yard-id 1
standfast slotting show 1
standfast slotting apply 1
standfast slotting archive 1
```

## Pick frequency

Frequency is counted from the audit trail's
`component_location.pick` rows at locations in the yard over
the window (default 90 days, at most 730): exact pick events
and pick quantity per component. `velocity_bp` is the
component's floored share of the yard's total picked
quantity in basis points, and `null` — never a fake zero —
when nothing was picked in the window.

## How a plan is built

- For each component picked at the yard, the shortfall is
  pick quantity minus serviceable stock already located at
  the yard. No shortfall, no line.
- Sources are serviceable stock at active locations in
  *other* yards, largest holding first. Transfers are
  yard-to-yard by construction, so a plan never suggests
  moving stock within the yard it serves.
- The target is an active bay or rack location in the demand
  yard with headroom: stated capacity minus located units.
  Capacity 0 means no stated limit, as elsewhere. A yard
  with no bay/rack target refuses the plan
  (`slotting_no_target_location`) rather than guessing.
- Each line's quantity is the smallest of shortfall, source
  holding and remaining target headroom. Headroom is
  reserved greedily in velocity order, so the fastest-moving
  components claim space first and later lines see what is
  left. Every line records its pick events, pick quantity
  and velocity, so the suggestion can be audited against the
  history that produced it.

## Applying

Applying is segregated from the plan's creator
(`slotting_apply_segregated`), happens exactly once, and
creates one draft transfer order per source yard through the
normal transfer path — stock does not move until those
transfers are dispatched and received like any other. Lines
are stamped with their transfer order. An empty plan (the
yard already holds what it picks) cannot be applied
(`slotting_plan_empty`); archive it instead. Archiving is
for drafts only.

## Reports and wiring

`report slotting-summary` counts plans by status and the
draft suggestion volume in lines and units. Export carries
`slotting_plans` and `slotting_plan_lines`; doctor checks
apply segregation, transfer linkage and that lines move
stock between yards into the demand yard; metrics count
draft lines, draft units and drafts older than 14 days,
with the `slotting_draft_lines` KPI. API: `slotting.plan`,
`slotting.list`, `slotting.get`, `slotting.apply`,
`slotting.archive`, `slotting.frequency`,
`slotting.summary`.
