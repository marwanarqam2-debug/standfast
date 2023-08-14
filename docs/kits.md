# Kits and tagged units

## Kits (bundles)

A kit is a named recipe of components — the tower kit, the loading-bay
kit — with an optional discount in basis points. Kits are retired,
never deleted, and their code never changes, so a kit named on an old
hire still means the same recipe family.

- `kit create --code TOWER-6 --name "6m tower" --discount-bp 1000`
  defines a kit; `kit item-set ID --sku TUBE-3 --quantity 8` sets one
  ingredient. A retired component cannot join a kit.
- `kit availability ID` reports whole kits buildable from current
  availability: the scarcest ingredient decides, and the limiting
  SKUs are named. Cross-hired stock counts, exactly as it does for
  ordinary hire lines.
- `kit pick-list ID --quantity N` shows what to pick, what is located
  in serviceable yard pools, and any shortfall explicitly.
- `kit apply-hire ID --hire-id H --quantity N` and `kit apply-quote`
  explode the recipe into ordinary hire/quote lines. Rates resolve
  exactly as for a hand-added line (contract rate card, customer price
  list, standard rate, customer and duration discounts) and the kit
  discount is applied last, half-up per unit per week. The discount
  is snapshotted on the application record, so later kit edits never
  reprice a hire already made.
- `kit price-preview ID --customer-id C --weeks N` shows what a kit
  would cost that customer, with the saving against undiscounted
  rates, without applying anything. It uses the same resolution
  order, so the preview cannot promise a price application would not
  charge.
- `kit duplicate ID --code TOWER-6B` copies a recipe under a new code.
- `report kit-returns --hire-id H` checks return completeness for
  the kits on a hire: expected units (applications × current recipe)
  against returned/damaged/lost accounted on the hire lines, capped
  per SKU so non-kit units cannot over-complete a kit.
- `report kit-usage` ranks kits by applications to hires and quotes.

Applying a kit to a reserved hire checks stock like any line addition;
an application that cannot be fulfilled leaves no partial lines.

## Tagged units (serialised items)

Most stock is pooled by quantity. High-value items — a hoist, a stair
unit, a loading-bay gate — also carry a serial and a barcode/RFID
code so one physical unit can be followed.

A tag **names** stock; it never creates it. Registering a unit is
refused when tags would exceed the pool (`stock_total - stock_lost`),
and every condition scan moves the pooled counters in the same
transaction, so the tagged and pooled views cannot drift:

| Scan | From | Pool effect |
|---|---|---|
| `out` (needs `--hire-id`) | in yard | none — the hire line commits the quantity |
| `in` | on hire, or damaged (repaired) | damaged pool −1 when repaired |
| `inspection` | in yard / on hire / damaged | none; diary entry only |
| `damage` | in yard | damaged pool +1 |
| `lost` | in yard / damaged | lost pool +1 (damaged −1 if damaged) |
| `found` | lost | lost pool −1 |
| `retire` | in yard / damaged | total −1 (damaged −1 if damaged) |

Scan-out is refused when the hire has no line for the component or
already holds that many tagged units against the line, so tags cannot
promise more than the hire took. Loss or damage **on hire** is
recorded through hire returns (which move the pools); the unit is
then scanned in, damaged, or lost from the yard side as appropriate.

- `tag register --code TAG-001 --sku HOIST-1 --serial SN-1` names one
  unit; `tag register-range --code-prefix TAG- --count 50 --sku
  HOIST-1` registers a numbered run atomically — one taken code or a
  pool too small refuses the whole run.
- `tag scan ID EVENT [--hire-id H] [--location-id L]` records a scan;
  every scan is kept in the unit's history (`tag show ID`,
  `tag history [--code TAG-001]`).
- `report tagged-missing [--as-of DATE]` lists units scanned out past
  their hire's expected end, or to a hire no longer live.
- `report tagged-stale [--stale-days N]` lists in-yard units not
  scanned recently — the stocktake shortlist.
- `report tagged-summary` reconciles tags against pools per
  component; `report tagged-labels` prints label-sheet rows.
- `notify credit-reminders` also queues missing-tag chases to the
  company email (record only; nothing is sent externally).

The doctor checks `tagged_units_within_pool`,
`tagged_damaged_within_pool` and `tagged_out_matches_hire_lines`
watch the conservation rules continuously.
