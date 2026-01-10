# Component lifecycle

Stock pools answer "how many can go out today?". The lifecycle
record answers a different question: "how old is the fleet, when
does it wear out, and what will replacing it cost?" The two are
kept apart on purpose. Lifecycle events are the planning record;
stock pools are the quantity record. Recording an event never
moves a pool, and moving a pool never invents history. Reports
reconcile the two; nothing silently merges them.

## Events

Each component line can carry an append-only, chronological event
history (migration 60):

- `acquired` — quantity bought, optionally with unit cost in cents
  and supplier name (supplier is only meaningful here).
- `commissioned` — quantity put into service. Once any acquisition
  is recorded, commissioned may not exceed acquired; with no
  acquisition on record, a commissioned opening balance is allowed
  so an existing fleet can be brought onto the record honestly.
- `refurbished` — quantity refurbished; may not exceed the
  quantity in service.
- `retired` — quantity withdrawn; may not exceed the quantity in
  service.

Events must be chronological per component line: a backdated event
that would rewrite the sequence is refused, not reordered. Every
recording is audited with its actor. `doctor` re-checks coherence
(retired never exceeds the effective fleet, events in order) so a
direct database edit cannot quietly break the record.

```text
lifecycle record --sku TUBE-48 --kind acquired --quantity 500 \
  --occurred-on 2016-04-01 --unit-cost-cents 900 --supplier-name SteelCo
lifecycle record --sku TUBE-48 --kind retired --quantity 20 \
  --occurred-on 2025-11-15
lifecycle events [--sku TUBE-48] [--kind retired]
lifecycle show --sku TUBE-48
```

## Expected life and age profile

`lifecycle set-life --sku TUBE-48 --years 10` records the expected
service life (0 clears it back to unrecorded). The age profile
classifies every line as `unrecorded`, `in_life`,
`due_within_window`, `past_expected_life` or `fully_retired`.
Age runs from the first acquired or commissioned event; end of
expected life is the calendar anniversary (29 February clamps to
28 February in non-leap years). A line with no events or no
expected life is `unrecorded` — it is never aged by guesswork.
The due window is the `lifecycle.due_within_days` setting
(default 365 days).

```text
lifecycle age-profile --as-of 2026-06-01
report lifecycle-age --as-of 2026-06-01
```

## Remaining life

`lifecycle remaining --sku TUBE-48 --as-of 2026-06-01` gives two
figures and states its method in every result:

- **Calendar**: exact days from `as_of` to end of expected life
  (negative when past it).
- **Wear-adjusted**: calendar remaining scaled by reference
  utilisation over actual utilisation. Actual utilisation is
  unit-days on hire over in-service unit-days since the line
  entered service; the reference is 50%. The scale is bounded to
  [0.5×, 2×] so a quiet month cannot double a fleet's life, and
  the arithmetic is exact fractions rounded half-up once. With no
  recorded usage the wear-adjusted figure is `null`, not a guess.

## Replacement forecast

`lifecycle forecast --as-of 2026-06-01 --years 5` buckets the
in-service quantity reaching end of expected life by year and
prices it at today's replacement cost, in exact cents. Overdue
lines land in the first bucket rather than disappearing.
Unrecorded lines and lines beyond the horizon are counted
separately so the forecast total never pretends to cover the
whole fleet. `lifecycle summary` gives the headline counts,
capital at risk (past-life plus due-window lines at replacement
cost), acquired capital and unpriced acquired quantity.

## Wiring

- `notify lifecycle-reminders` queues a weekly-deduped internal
  reminder per line past expected life or due within the window
  (template `lifecycle_replacement_due`). Record only; nothing is
  sent externally.
- `document lifecycle COMPONENT_ID` renders the lifecycle
  statement (fleet totals and event table); saving numbers and
  audits it like every document.
- Export includes `component_lifecycle_events` and each
  component's `expected_life_years`; import restores both.
- Metrics carry a `lifecycle` section and the
  `components_past_expected_life` KPI.
- API methods: `lifecycle.record`, `lifecycle.events`,
  `lifecycle.get`, `lifecycle.set_life`, `lifecycle.age_profile`,
  `lifecycle.remaining`, `lifecycle.forecast`,
  `lifecycle.summary`.
