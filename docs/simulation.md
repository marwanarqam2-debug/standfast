# What-if simulation and audit analytics

## Simulation scenarios

A scenario is a named set of assumptions — a price change and a
demand change in basis points (100 bp = 1%, range −9000 to
+100000), a horizon in weeks (1–104, default 13), a forecast
history window (4–260 weeks, default 26) and optional fleet
purchases — that a run projects against the demand forecast
without touching live data. Scenarios are drafts until archived;
archived scenarios refuse runs and purchase changes.

```sh
standfast scenario add --name "Price rise" --price-change-bp 1000 --horizon-weeks 13
standfast scenario purchase-add 1 --sku TUBE-48-3M --quantity 50 --unit-cost 42.00
standfast scenario run 1 --as-of 2026-03-02
standfast scenario compare 1 2
```

A run forecasts mean and peak weekly demand per component from
hire history (the same exact-rational forecast as
[forecasting.md](forecasting.md)), scales demand and catalogue
weekly rates by the scenario's basis points, and caps served
units at the fleet: serviceable on hand plus on order, plus the
scenario's purchases for the projected case. Revenue is served
units × rate × horizon, summed exactly and rounded half-up once
at the total. The result reports baseline and projected revenue,
the delta, purchase cost, net benefit (delta − purchase cost),
fleet utilisation in basis points (`null` when there is no
fleet), and per-component shortfall: peak demand the fleet
cannot serve.

Every result is labelled `projection` and carries its
assumptions in the output, including that it is a projection,
not a booking. Runs are stored with the full result so a number
quoted in a meeting can be reproduced and compared later
(`scenario runs`, `scenario run-show`, `scenario compare` —
headline deltas of the second run minus the first). Running a
scenario mutates nothing operational: stock, hires and prices
are read, never written. The doctor checks that every stored
run still carries its projection label and assumptions, and
that purchase lines target active components.

## Audit analytics

Every mutation writes the audit trail, so the trail can answer
questions the operational tables cannot:

```sh
standfast audit actors [--since DATE] [--until DATE]
standfast audit heatmap [--since DATE] [--until DATE]
standfast audit segregation
standfast audit dormant [--as-of DATE] [--days N]
standfast audit summary [--as-of DATE]
```

- `actors` — mutations per actor with distinct actions/entities,
  first/last seen and share of the whole in basis points.
- `heatmap` — mutations per entity type per day, with per-entity
  totals and actor counts.
- `segregation` — records where the same actor performed both
  sides of a segregated pair (stocktake submit/approve, risk
  assessment create/approve, subcontractor invoice
  receive/approve, pay-run create/approve, journal period
  lock/unlock, permit create/approve). Where the service
  enforces the split, a finding means data that predates the
  rule or bypassed the service and should be investigated;
  where it does not, a finding is a review prompt, not proof of
  wrongdoing. The report says which reading applies per pair.
  The doctor counts enforced-pair findings as problems.
- `dormant` — actors whose last mutation predates the cutoff,
  customers who existed before the cutoff with no hire started
  and no invoice issued since, and active components with no
  hire line started since. The definitions travel with the
  output because "dormant" means nothing without them.
- `summary` — headline counts: mutations, actors, actions,
  entity types, segregation findings, dormant actors (90 days).

The same reports are on the local API as `simulation.*` and
`audit.*` methods (see [api.md](api.md)), and simulation
scenarios, purchases and runs are part of the JSON export.
