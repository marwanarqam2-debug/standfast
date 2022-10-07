# Pricing

Standfast prices hire lines from rules, then snapshots the result.
Editing a rule never reprices a hire or quote that already exists.

## Resolution order

For each component line added to a hire or quote, the weekly rate
resolves in this order:

1. **Explicit rate** typed on the line. Final: no discounts stack on
   a rate a human entered.
2. **Customer price list**: the list assigned to the customer, if it
   is `active`, valid on the hire start date (`valid_from` /
   `valid_to` inclusive, either may be open), and carries an item
   for the component.
3. **Standard catalogue rate** (`weekly_hire_rate_cents`).

Then two discounts apply in sequence, each rounded half up to whole
cents:

- the customer's **discount** in basis points (1000 bp = 10%), then
- the **duration discount**: the largest `min_weeks` threshold not
  above the line's weeks (hire period weeks for hire lines, line
  weeks for quote lines).

Example: list rate 800c, customer discount 1000 bp, duration
discount 500 bp at 4+ weeks, 6-week hire: 800 → 720 → 684c/week.
The resolved rate and its source are recorded in the audit detail;
the rate itself is snapshotted on the line.

## Price lists

A price list is a named rate card: `draft` while being built,
`active` when it prices lines, `archived` when retired (archived
lists are frozen and cannot reopen). Items are per-component weekly
rates. Every item set/remove and every bulk change writes a
`price_change_history` row with old rate, new rate and reason;
`pricing history` reads it back.

Customers carry a pricing tier label (`standard`, `trade`,
`contract`, `partner` — a label for reporting, the discount and
list do the work), a discount, and an optional assigned list:
`pricing customer <id> --tier trade --discount-bp 1000
--price-list-id 1`. `--clear-price-list` unassigns explicitly.

## Bulk adjustment

`pricing bulk-adjust --change-bp 500` moves every rate on a list
(or every standard catalogue rate without `--price-list-id`) by a
signed basis-point change, rounded half up per rate. `--dry-run`
returns the identical preview and writes nothing — no history, no
audit. Note that +500 bp then −500 bp is not an exact inverse;
rounding is per rate and documented, not hidden.

## Margin report

`pricing margin` shows each component's weekly rate (list rate
where present, else standard, source named) against replacement
cost: `payback_weeks` is replacement cost divided by weekly rate,
rounded up — hire-weeks until the rate repays the unit. A zero rate
has no payback (`null`), never infinity.

## Hire extensions and variations

- `hire extend <id> --expected-end <date> --reason ...` moves the
  expected end later (draft, reserved or on-hire). Availability is
  committed by status, not date window, so extension cannot
  double-promise stock; reserved/on-hire extensions re-run the
  credit check at the new value and roll back if it fails.
  Shortening is refused: that is an early return.
- `hire vary-line <id> --sku ... --quantity N --reason ...` sets a
  line quantity on a draft/reserved hire; 0 removes the line and
  frees its commitment. Increases on a reserved hire must be
  available now and pass the credit check; decreases never go below
  units already accounted.
- `hire early-credit <id> --actual-end <date>` calculates the
  credit for finishing early: whole chargeable weeks saved (the
  one-week minimum still applies, so finishing inside week one
  credits nothing) at snapshotted rates. It is a calculation, not a
  posting — apply it as a credit note against the invoice.
- `hire variations <id>` lists the extension/variation audit trail.
