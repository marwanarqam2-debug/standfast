# Purchasing and suppliers

Replacement stock is bought from suppliers against purchase orders,
received in whole or in part through goods receipts, and suggested
automatically when availability falls below a component's reorder
point. Prices are snapshotted onto orders, receipts conserve stock
exactly, and over-receipt is refused rather than quietly accepted.

## Suppliers and price lists

```bash
standfast --db yard.db --actor sam supplier add --name TubeCo \
    --email sales@tubeco.example --payment-terms-days 45
standfast --db yard.db --actor sam supplier price 1 --sku TUBE-48 \
    --unit-price 15.00 --lead-days 5 --minimum-order-quantity 10
standfast --db yard.db supplier prices --sku TUBE-48
standfast --db yard.db supplier show 1
```

A supplier has contact details, payment terms and a status.
`supplier update` changes the fields given (an empty string clears an
optional field); renaming onto another supplier is refused.
Deactivating a supplier with open purchase orders — draft, sent or
part-received — is refused (`supplier_has_open_orders`): those orders
must be received or cancelled first, so nothing is stranded.

The price list records, per component, the unit price, lead days,
minimum order quantity and the supplier's own SKU. Re-pricing updates
the row in place and reactivates it if withdrawn; `supplier unprice`
withdraws a price without deleting its history. `supplier prices`
lists cheapest first per component, shortest lead breaking ties.
Pricing a retired component is allowed, so a replacement line can be
sourced before it is reactivated; ordering one is not.

## Purchase orders

```bash
standfast --db yard.db --actor sam purchase-order create \
    --supplier-id 1 --tax-rate-bp 2000
standfast --db yard.db --actor sam purchase-order add-line 1 \
    --sku TUBE-48 --quantity 20
standfast --db yard.db --actor sam purchase-order send 1 --date 2026-01-05
```

An order (`PO-000001`, …) is drafted against one active supplier and
priced line by line. A line's unit price defaults to the supplier's
active price list and is **snapshotted**: re-pricing the supplier
never rewrites a placed order. An explicit `--unit-price` overrides
it for a one-off deal; with neither, the line is refused
(`supplier_price_missing`). Adding a component already on the order
increases its quantity, but only at the same unit price — two prices
for one component would make receipts ambiguous. Minimum order
quantities from the price list are enforced on the resulting line.
Lines can be added and removed only while the order is a draft.

Tax is charged once on the subtotal in basis points
(`--tax-rate-bp 2000` is 20%), rounded half up to the cent, exactly
as on invoices and quotes, so splitting a line never changes the tax.
Totals reconcile in the schema: `total = subtotal + tax`, always.

Sending requires at least one line and an active supplier. The
expected date defaults to the sent date plus the longest lead time
on the price list for the ordered components, and may not precede
the sent date. Cancelling needs a reason: draft and sent orders
cancel outright, and a part-received order cancels only its
outstanding remainder — goods already received stay in stock and on
the receipt history, and the remainder stops counting as on-order.
A fully received order cannot be cancelled; there is nothing left to
cancel.

## Goods receipts

```bash
standfast --db yard.db --actor sam purchase-order receive 1 \
    --line TUBE-48:12 --date 2026-01-09 --location-id 1
standfast --db yard.db purchase-order show 1
standfast --db yard.db purchase-order receipts 1
```

A goods receipt (`GRN-000001`, …) is one delivery against one sent
order. It may fulfil the order in full or in part; the order is
`part_received` until every line is complete, then `received`.
Every line is checked before anything is written: the component must
be on the order, the quantity positive, a component may appear only
once per receipt, and the quantity may not exceed the line's
outstanding quantity — over-receipt is refused with the exact
numbers (`receipt_exceeds_outstanding`), because the yard does not
silently accept, and pay for, stock it did not order. A receipt
dated before the order was sent is refused. The whole receipt rolls
back if any line is wrong.

Receiving increases owned stock (`stock_total`) in the same
transaction as the receipt record, so the pools and the paperwork
can never disagree. With `--location-id`, every received unit is put
away serviceable at that location in the same transaction: the
location must be usable, have capacity for the whole delivery, and
the located total must still reconcile with the stock pools
afterwards. If any of that fails, the receipt itself is refused too
— goods are never booked in but left nowhere.

## Reorder suggestions

Each component may carry a reorder point
(`component add --reorder-point N`, `component reorder-point SKU
--quantity N`; 0 means not configured). `report reorder` lists
components whose stock position has fallen below their point, where
the position is stated once and used everywhere:

- *available* = owned − damaged − lost − committed to live hires;
- *on-order* = outstanding quantities on sent and part-received
  purchase orders (drafts do not count);
- *position* = available + on-order — equivalently, serviceable
  stock on hand plus on-order against committed demand plus the
  reorder buffer;
- *shortfall* = reorder point − position, when positive. Exactly at
  the point is covered; no suggestion is made.

Suggestions name the cheapest active supplier price (shortest lead
breaks ties), round the suggested quantity up to that supplier's
minimum order quantity, and estimate the cost. A component nobody
prices still appears, with no supplier named — the shortfall is real
even if the sourcing is not. Retired components never appear: the
yard is running them down, not restocking them.

## Supplier and ageing reports

`report suppliers` gives, per supplier: priced components and average
promised lead days from the price list; orders sent, open and fully
received; ordered value (ex-tax, sent and not cancelled), received
value (ex-tax, including the received part of an order whose
remainder was cancelled) and outstanding value; actual lead time
sent-to-fully-received and the on-time percentage against expected
dates. Averages round to one decimal; `None` means no data, not zero.

`report purchase-order-ageing [--as-of DATE]` lists open orders —
sent and part-received only; drafts have not been promised to anyone
— by age from the sent date and overdue bucket from the expected
date: `not_due`, `overdue_1_7`, `overdue_8_30`, `overdue_31_plus`.
An order expected today is not yet overdue. Most overdue first, so
the top of the list is who to chase, with outstanding quantity and
value per order.

Supplier performance is derived from this same record: lead
adherence, gate rejects recorded against receipts
(`goods-receipt rejects`), and price variance against the
current price list, with segregated review cases. See
[supplier-performance.md](supplier-performance.md).
