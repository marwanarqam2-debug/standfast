# Yard capacity planning

A capacity plan snapshots every active location in every active
yard — stated capacity, units actually located there in both
condition pools — and projects that stock by a stated growth
assumption over a horizon, so "will it fit?" is answered with
stored, reproducible numbers rather than a guess.

```sh
standfast capacity add --name Winter --as-of 2026-12-20 --growth-bp 2000
standfast capacity overflow 1
standfast capacity suggestions 1
standfast capacity apply 1
standfast capacity archive 1
```

## Arithmetic

Projection is exact: `projected = ceil(current × (10000 +
growth_bp) / 10000)`. Growth may be negative (shrinkage), down
to −9000bp. Overflow is `max(0, projected − capacity)` for
capped locations. A capacity of 0 means no stated limit:
utilisation is reported as `null`, never a fake percentage, and
overflow is 0. Utilisation is floor basis points of capacity.
The doctor recomputes every stored line and flags any that do
not reconcile.

## Rebalancing

Suggestions move serviceable units from projected-overflow
locations to capped locations in other yards with projected
headroom, largest overflow first, deterministic by location id.
Quantities never exceed the serviceable units actually located
at the source, the source overflow, or the destination
headroom. Uncapped destinations are not suggested: headroom
there is unstated, not infinite.

Applying a plan creates one draft transfer order per (origin
yard, destination yard) pair, exactly once; draft transfers
reserve nothing, and dispatch still checks the stock. A plan
with no possible moves applies with zero transfers, recording
the decision. `capacity compare PLAN OTHER` diffs two plans line by line by
location, reporting added and removed locations rather than
dropping them. Draft plans projecting overflow queue a weekly
internal reminder (`notify capacity-reminders`, record only).
Plans and lines join the JSON export, metrics, KPI snapshots
(`capacity_draft_overflow_units`), and the API (`capacity.*`).
