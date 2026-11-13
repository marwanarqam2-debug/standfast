# Command reference

Global options come before the subcommand:

```
standfast [--db PATH] [--actor NAME] [--json] <command> ...
```

- `--db` — database path (default `standfast.db`, or `$STANDFAST_DB`).
- `--actor` — who is making changes (or `$STANDFAST_ACTOR`). Required for
  every mutation; recorded in the audit trail.
- `--json` — machine-readable output. Errors are emitted as
  `{"error": {"code": ..., "message": ...}}` on stderr.

Environment variables (see `.env.example`): `STANDFAST_DB`,
`STANDFAST_ACTOR`, `STANDFAST_LOG_FORMAT` (`text` or `json`) and
`STANDFAST_LOG_LEVEL` (default `WARNING`; `INFO` records every command,
completed or failed, with its actor). Logs go to stderr, so `--json` stdout stays
clean; argument values are never logged.

Exit codes: `0` answered, `1` negative or partial answer (not found,
conflict, illegal state), `2` unusable input or environment.

## Setup

| Command | Purpose |
|---|---|
| `init` | Create the database and apply migrations (idempotent) |
| `health` | Database, schema-version and integrity status; exit 0 when healthy, 2 otherwise |
| `doctor` | Deep consistency checks: stock pools, availability, invoice/quote totals, references, audit actors, foreign keys, saved designs recompute; exit 1 on problems, 2 if unusable |

## Customers and sites

| Command | Purpose |
|---|---|
| `customer add --name NAME [--contact-name N] [--email E] [--phone P] [--address A] [--credit-limit AMOUNT] [--payment-terms-days N]` | Add a customer. A credit limit of `0` means no limit is set; payment terms default to 30 days |
| `customer list [--status active\|on_hold\|closed]` | List customers |
| `customer show ID` | Show one customer |
| `customer update ID [--name N] [--contact-name N] [--email E] [--phone P] [--address A] [--credit-limit AMOUNT] [--payment-terms-days N]` | Update fields; omitted fields keep their values, an empty value clears an optional field |
| `customer status ID active\|on_hold\|closed` | Change status; closing is refused while hires are live or invoices unpaid |
| `customer statement ID [--as-of DATE]` | Issued invoices, payments and credit notes in date order with a running balance; `--as-of` shows the account as it stood then |
| `site add --customer-id ID --name NAME [--address A] [--access-notes N]` | Add a delivery site |
| `site list [--customer-id ID]` | List sites |

## Components and stock

| Command | Purpose |
|---|---|
| `component add --sku SKU --name NAME --category CATEGORY [--stock N] [--weekly-rate AMOUNT] [--replacement-cost AMOUNT] [--weight-grams N] [--reorder-point N] [--description D]` | Add a stocked component. Categories: tube, coupler, board, fitting, ladder, access, protection, other. A reorder point of 0 means not configured |
| `component list [--category CATEGORY]` | List components with committed and available quantities |
| `component show SKU` | Show one component |
| `component adjust SKU --delta N --reason TEXT` | Receive stock (positive) or write it off (negative); a write-off cannot go below committed, damaged or lost units |
| `component repair SKU --quantity N` | Return damaged units to the available pool; units claimed by an open repair order cannot be repaired directly |
| `component update SKU [--name N] [--category C] [--description D] [--weekly-rate AMOUNT] [--replacement-cost AMOUNT] [--weight-grams N] [--reorder-point N]` | Update catalogue fields (stock quantities move through adjust/repair, not here) |
| `component status SKU active\|retired` | Retire or reactivate; retiring is refused while units are committed to live hires |
| `component reorder-point SKU --quantity N` | Set the availability level that triggers reorder suggestions (0 = not configured) |
| `stock list` | All components with availability |
| `stock low [--threshold N]` | Components at or below an availability threshold |

Availability is derived, never stored:
`available = stock_total - stock_damaged - stock_lost - committed`,
where *committed* is the outstanding quantity on reserved and on-hire
contracts.

## Hires

| Command | Purpose |
|---|---|
| `hire create --customer-id ID --start DATE --expected-end DATE [--site-id ID] [--deposit AMOUNT] [--notes TEXT]` | Create a draft hire (reference `SF-000001`, …) |
| `hire add-line ID --sku SKU --quantity N [--weekly-rate AMOUNT]` | Add or increase a line (draft or reserved; reserved checks availability immediately) |
| `hire remove-line ID --sku SKU` | Remove a line (draft only) |
| `hire show ID` | Hire with lines and outstanding quantities |
| `hire list [--status STATUS] [--customer-id ID]` | List hires |
| `hire quote ID` | Weekly hire total for the expected period, plus deposit |
| `hire reserve ID` | Commit stock for every line, atomically; also checks customer status and credit limit |
| `hire dispatch ID` | Reserved stock leaves the yard |
| `hire return ID --sku SKU [--returned N] [--damaged N] [--lost N] [--date DATE]` | Account for units; damaged/lost are charged at replacement cost and move into those stock pools. The hire becomes `off_hired` when every line is fully accounted for |
| `hire cancel ID` | Cancel a draft or reserved hire, releasing committed stock |
| `hire close ID` | Close an off-hired hire |

Hire billing is weekly with a one-week minimum. Chargeable days run from
the start date up to but not including the end date, so Monday to Monday
is exactly one week and eight days bills two.

## Crews and vehicles

| Command | Purpose |
|---|---|
| `crew add --name NAME [--member NAME:ROLE]... [--notes TEXT]` | Add a crew. Roles: supervisor, advanced, scaffolder, labourer, driver |
| `crew list [--status active\|inactive]` | List crews with member counts |
| `vehicle add --registration REG [--kind truck\|flatbed\|van\|pickup\|other] [--payload-kg N] [--volume-litres N] [--capacity-kg N] [--notes TEXT]` | Add a vehicle (registration stored upper-case). Payload is the legal load limit; `--capacity-kg` is its legacy name and must agree if both are given |
| `vehicle list [--status active\|maintenance\|retired]` | List vehicles |

## Yards and locations

| Command | Purpose |
|---|---|
| `yard add --name NAME [--address TEXT] [--notes TEXT]` | Add a yard |
| `yard list [--status active\|closed]` | List yards with location and stored-unit counts |
| `yard show ID` | Show one yard |
| `yard status ID active\|closed` | Close or reopen; closing is refused with stock stored or live deliveries |
| `location add --yard-id ID --code CODE [--kind bay\|rack\|quarantine] [--capacity N] [--notes TEXT]` | Add a location (code stored upper-case, unique within the yard). Capacity 0 means no stated limit |
| `location list [--yard-id ID] [--status active\|blocked\|closed]` | List locations with stored units and remaining capacity |
| `location show ID` | Show one location |
| `location status ID active\|blocked\|closed` | Block, close or reopen; a location holding stock cannot leave service |
| `component-location put-away --sku SKU --location-id ID --quantity N [--pool serviceable\|damaged]` | Shelve units, under quantity conservation and location capacity |
| `component-location pick --sku SKU --location-id ID --quantity N [--pool POOL]` | Take units off a shelf (they become unlocated) |
| `component-location move --sku SKU --from-location-id ID --to-location-id ID --quantity N [--pool POOL]` | Move units between locations, conserving the located total |
| `component-location list [--sku SKU] [--location-id ID]` | List shelved quantities |

Located quantities may lag the stock pools (unlocated stock) but never
exceed what the reconciliation rule expects in yards — see
[transport.md](transport.md). Put-away beyond that is refused
(`location_exceeds_stock`, exit 1), as is overfilling a location
(`location_capacity_exceeded`, with the exact excess).

## Deliveries

| Command | Purpose |
|---|---|
| `delivery plan --kind delivery\|collection\|transfer [--hire-id ID] [--job-id ID] [--vehicle-id ID] [--driver-member-id ID] [--from-yard-id ID] [--to-yard-id ID] [--date DATE] [--window-start HH:MM] [--window-end HH:MM] [--distance-km KM] [--waiting-minutes N] [--base-charge AMOUNT] [--per-km-rate AMOUNT] [--waiting-block-charge AMOUNT] [--line SKU:QTY]... [--notes TEXT]` | Plan a trip (reference `DLV-000001`, …). Lines default from the hire; date and window may be inherited from a linked job |
| `delivery list [--status STATUS] [--kind KIND] [--hire-id ID] [--vehicle-id ID] [--driver-member-id ID] [--from DATE] [--to DATE]` | Deliveries in schedule order with totals |
| `delivery show ID` | Show one delivery with its lines |
| `delivery load-plan ID [--vehicle-id ID]` | Planned weight against payload: exact excess and a multi-trip split suggestion |
| `delivery load ID [--vehicle-id ID] [--driver-member-id ID] [--loaded-line SKU:QTY]...` | Load onto the vehicle; overload and unrecorded payload are refused |
| `delivery unload ID` | Loaded → planned, clearing loaded quantities |
| `delivery dispatch ID [--driver-member-id ID]` | Loaded → in transit; a driver must be named |
| `delivery complete ID --received-by NAME [--delivered-line SKU:QTY]... [--condition SKU:NOTE]... [--waiting-minutes N] [--delivered-at TIMESTAMP] [--record-returns] [--damaged-line SKU:QTY]...` | Record proof of delivery. `--record-returns` (collections) records the hire return atomically |
| `delivery fail ID --reason TEXT [--waiting-minutes N]` | Mark a live delivery failed; the charge stands |
| `delivery cancel ID --reason TEXT` | Cancel a planned delivery, freeing its slots |
| `delivery reschedule ID --date DATE --window-start HH:MM --window-end HH:MM [--vehicle-id ID] [--driver-member-id ID]` | Move a planned delivery; conflicts are re-checked |
| `delivery note ID` | The delivery note as text, or structured data with `--json` |

Vehicle and driver cannot be double-booked across deliveries or the
job diary. Charges are base + per-kilometre + waiting blocks, in
integer cents, with rates snapshotted at planning — see
[transport.md](transport.md) for the full rules.

## Jobs

| Command | Purpose |
|---|---|
| `job schedule --kind KIND --date DATE --start HH:MM --end HH:MM [--hire-id ID] [--customer-id ID] [--site-id ID] [--crew-id ID] [--vehicle-id ID] [--permit-required] [--rams-required] [--notes TEXT]` | Book a job (reference `JOB-000001`, …). Kinds: erect, dismantle, inspect, deliver, collect, repair |
| `job list [--from DATE] [--to DATE] [--crew-id ID] [--vehicle-id ID] [--status STATUS] [--kind KIND] [--hire-id ID]` | The diary, in date and start-time order |
| `job show ID` | Show one job |
| `job reschedule ID --date DATE --start HH:MM --end HH:MM [--crew-id ID] [--vehicle-id ID]` | Move a scheduled job; conflicts are re-checked |
| `job start ID` | Scheduled → in progress |
| `job complete ID [--inspection-result pass\|fail\|advisory] [--defect SEVERITY:TEXT]... [--inspected-on DATE] [--next-due DATE] [--override-reason TEXT]` | In progress → completed. Inspect jobs may record the inspection here, atomically |
| `job cancel ID [--reason TEXT]` | Cancel a scheduled or in-progress job, freeing its slot |

A crew or vehicle cannot be double-booked: overlapping jobs on the same
date for the same crew or vehicle are refused (`crew_conflict` /
`vehicle_conflict`, exit 1); back-to-back jobs are fine. Job kinds are
checked against the hire state — erect needs a reserved or on-hire hire,
dismantle an on-hire or off-hired one, inspect an on-hire one — and
nothing can be booked against a cancelled or closed hire. When a hire is
given, its customer and site are filled in from the hire. When
certification requirements are configured, scheduling and rescheduling
refuse a crew lacking a required card on that date, naming every gap
(`crew_not_eligible`); existing bookings are grandfathered. A
`--permit-required` job cannot start without an approved permit
covering its date, nor a `--rams-required` job without an approved
risk assessment — see [safety.md](safety.md).

## Inspections

| Command | Purpose |
|---|---|
| `inspection record --hire-id ID --date DATE --result pass\|fail\|advisory [--defect SEVERITY:TEXT]... [--next-due DATE] [--override-reason TEXT] [--notes TEXT]` | Record a statutory inspection of an on-hire hire. Severities: minor, major, critical |
| `inspection list --hire-id ID` | Full inspection history with defects, oldest first |
| `inspection due [--as-of DATE] [--within-days N]` | On-hire hires whose next inspection is due or overdue |

The next inspection is due seven days after the last one. `--next-due`
may bring it forward (for example after a failure) with an
`--override-reason`, but never beyond the seven-day statutory maximum.
A fail must record at least one defect, and a pass cannot carry a major
or critical defect. A hire that has never been inspected is due from its
start date. A hire cannot close while a critical defect is open.

## Invoices and payments

| Command | Purpose |
|---|---|
| `invoice create --customer-id ID [--hire-id ID] [--tax-rate-bp N] [--payment-terms-days N] [--notes TEXT]` | Create a draft invoice (reference `INV-000001`, …). Terms default to the customer's and are snapshotted |
| `invoice from-hire HIRE_ID [--tax-rate-bp N] [--payment-terms-days N] [--no-deposit] [--notes TEXT]` | Draft an invoice from a hire: hire weeks to the actual (or expected) end, damage and loss at replacement cost, deposit applied |
| `invoice add-line ID --description TEXT --quantity N --unit-price AMOUNT [--kind manual\|transport] [--weeks N]` | Add a line to a draft invoice |
| `invoice remove-line ID LINE_ID` | Remove a line from a draft invoice |
| `invoice show ID [--as-of DATE]` | Invoice with lines, payments, credit notes and derived status |
| `invoice list [--customer-id ID] [--status STATUS] [--as-of DATE]` | List invoices; statuses: draft, issued, part_paid, paid, overdue, void |
| `invoice issue ID [--date DATE]` | Issue a draft: lines lock, due date is issue date plus payment terms |
| `invoice void ID --reason TEXT [--date DATE]` | Void a draft, or an issued invoice with no payments or credit notes |
| `invoice pay ID --amount AMOUNT [--date DATE] [--method bank_transfer\|card\|cash\|cheque\|other] [--reference TEXT]` | Record a payment, partial or in full |
| `invoice credit-note ID --amount AMOUNT --reason TEXT [--date DATE]` | Credit part of an issued invoice (reference `CN-000001`, …) |

The stored lifecycle is only draft/issued/void; part_paid, paid and
overdue are derived from the total, payments, credit notes and due
date, so they cannot disagree with the money. An invoice due today is
not overdue; it is overdue tomorrow, and overdue outranks part_paid in
the headline status (the underlying `payment_state` is always shown).

Tax is `--tax-rate-bp` basis points (2000 = 20%), charged once on the
subtotal and rounded half up to the cent -- never per line, so
splitting a line does not change the tax. The deposit held on a hire
is applied after tax, against the gross total: it is security, not a
discount. If the deposit exceeds charges plus tax, the total is
negative and the balance shows the refund due, uncapped.

One live invoice per hire: re-invoicing is refused until the first
invoice is voided, so damage cannot be charged twice. Overpayment is
refused (`payment_exceeds_balance`), never held as customer credit;
credit notes likewise cannot exceed the balance. Payments and credit
notes cannot predate the invoice. Unpaid issued invoices count
against the customer's credit limit when a hire is reserved, and a
customer cannot close while money is owed.

## Design take-off

| Command | Purpose |
|---|---|
| `design takeoff --facade-length M --height M [--bay-length M] [--lift-height M] [--width M] [--boarded-lifts N] [--load-class light\|medium\|heavy] [--tie-pattern PATTERN]` | Component quantities, weight, imposed load and erection/dismantle crew-hours for an independent tied scaffold |
| `design kinds` | List the eight design kinds and their spec fields |
| `design birdcage --length M --width M --height M [--boarded-lifts N]` | Birdcage grid take-off, boarded at the top by default |
| `design stair-tower --height M [--length M] [--width M] [--flights-per-lift 1\|2]` | Stair/access tower take-off |
| `design loading-bay --width M --depth M --height M [--gates N]` | Loading bay take-off, double-boarded platform |
| `design cantilever --projection M --width M [--back-span M] [--needles N]` | Cantilever take-off with ballast from the overturning moment |
| `design chimney-saddle --chimney-width M --chimney-depth M [--roof-pitch DEG]` | Chimney saddle take-off |
| `design temporary-roof --span M --length M [--pitch DEG] [--eaves-height M] [--bay-length M] [--sheeting corrugated\|tarpaulin]` | Temporary roof take-off with wind-uplift warning |
| `design propping --length M --width M --height M --imposed-load KG_M2 [--prop-capacity KG] [--max-spacing M]` | Propping grid take-off, exact load per prop |
| `design save --name NAME --kind KIND --spec-json JSON [--customer-id ID] [--site-id ID]` | Compute and save a design (spec and result together) |
| `design list [--status draft\|final\|superseded] [--kind KIND]` | List saved designs |
| `design show ID` | Saved design with spec and result |
| `design revise ID --spec-json JSON` | Next revision of a draft; the old row is superseded |
| `design finalise ID` | Lock a draft design as final |
| `design compare LEFT RIGHT` | Item and total differences between two designs |
| `design trace ID` | Design revisions, quotes raised and hires converted |
| `design template-add DESIGN_ID --name NAME` | Freeze a finalised design as a library template |
| `design template-list [--status active\|archived] [--kind KIND]` / `template-show ID` | Library templates with use counts; one with traced uses |
| `design template-instantiate ID --name NAME [--overrides-json JSON]` | New draft design from a template, recomputed |
| `design template-archive ID` / `template-usage` | Archive a template; usage stats, never-used named |

The take-off is pure arithmetic: it needs no database and no actor.
Load classes price at 75/200/300 kg/m²; tie patterns are
`every_bay_every_lift`, `alternate_bay_every_lift`,
`every_bay_alternate_lift` and `alternate_bay_alternate_lift`. Bays,
lifts and boards across the width round up to whole components, and
the result warns about part bays, part-height top lifts, unboarded
lifts and board overhang. **It is an estimating aid, not structural
certification** — every result carries that disclaimer. Formulas and
assumptions: [design.md](design.md).

## Quotes

| Command | Purpose |
|---|---|
| `quote create --customer-id ID --valid-until DATE --start DATE --end DATE [--site-id ID] [--deposit AMOUNT] [--tax-rate-bp N] [--notes TEXT]` | Create a draft quote (reference `Q-000001`, …); hire weeks derive from the period |
| `quote from-design --customer-id ID --valid-until DATE --start DATE --end DATE --facade-length M --height M [design options] [--sku-map ITEM=SKU]...` | Draft a quote priced from a design take-off; the take-off is stored on the quote |
| `quote from-saved-design DESIGN_ID --customer-id ID --valid-until DATE --start DATE --end DATE [--sku-map ITEM=SKU]...` | Draft a quote from a saved design of any kind, linked design -> quote -> hire; superseded designs cannot be quoted |
| `quote add-line ID [--kind component\|transport\|erection\|dismantle\|manual] [--sku SKU] [--description TEXT] --quantity N [--weekly-rate AMOUNT] [--weeks N]` | Add a line to a draft. Component lines default to the catalogue rate and the hire weeks; manual lines need a description and rate, weeks default to 1 |
| `quote remove-line ID LINE_ID` | Remove a line from a draft quote |
| `quote show ID` | Quote with lines, totals and any stored design |
| `quote list [--status STATUS] [--customer-id ID]` | List quotes; statuses: draft, sent, accepted, rejected, expired, converted |
| `quote send ID [--date DATE]` | Send a draft: lines lock. An empty or lapsed quote cannot be sent |
| `quote accept ID [--date DATE]` | Accept a sent quote; acceptance after `valid_until` is refused even before expiry |
| `quote reject ID [--date DATE]` | Reject a draft or sent quote |
| `quote expire ID [--date DATE]` | Expire a draft/sent quote past its validity (valid on the `valid_until` date itself) |
| `quote expire-sweep [--date DATE]` | Expire every lapsed open quote, reporting what lapsed |
| `quote convert ID [--date DATE]` | Convert an accepted quote to a draft hire, atomically and once only |
| `quote report` | Quote funnel: counts by status, acceptance and conversion rates, quoted/accepted/converted values |

Tax is charged once on the subtotal, rounded half up, as on invoices.
The deposit is held on top of the total (`total_due = total +
deposit`), never netted off. Conversion carries component lines into
the hire at the quoted rates; transport and labour lines stay on the
quote as the agreed record and hold no stock. The converted hire is a
draft — reserving it still runs the stock and credit checks. If a
component was retired after acceptance, conversion rolls back whole:
no hire is left behind and the quote stays accepted.

`quote from-design` maps each take-off item to a catalogue SKU
(standards `TUBE-STANDARD`, boards `BOARD-225`, right-angle couplers
`COUPLER-RA`, and so on); `--sku-map boards=BRD-38` overrides any of
them. Missing or retired SKUs are all named in one error and no
part-priced quote is created. Add erection, dismantle and transport
as manual lines afterwards, priced from the take-off's crew-hour and
weight estimates.

## Suppliers and purchasing

| Command | Purpose |
|---|---|
| `supplier add --name NAME [--contact-name N] [--email E] [--phone P] [--address A] [--payment-terms-days N] [--notes TEXT]` | Add a supplier |
| `supplier list [--status active\|inactive]` | List suppliers with priced-component counts |
| `supplier show ID` | Show a supplier with its active price list |
| `supplier update ID [--name N] [--contact-name N] [--email E] [--phone P] [--address A] [--payment-terms-days N] [--notes TEXT]` | Update the fields given; an empty string clears an optional field |
| `supplier status ID active\|inactive` | Deactivation is refused with open purchase orders |
| `supplier price ID --sku SKU --unit-price AMOUNT [--lead-days N] [--minimum-order-quantity N] [--supplier-sku S]` | Set or replace a price-list row |
| `supplier prices [--supplier-id ID] [--sku SKU] [--include-inactive]` | Price list, cheapest first per component |
| `supplier unprice ID --sku SKU` | Withdraw a price without deleting its history |
| `purchase-order create --supplier-id ID [--tax-rate-bp N] [--notes TEXT]` | Draft an order (`PO-000001`, …); tax in basis points, half up on the subtotal |
| `purchase-order add-line ID --sku SKU --quantity N [--unit-price AMOUNT]` | Add a line, snapshotting the supplier price; minimum order quantities enforced |
| `purchase-order remove-line ID --sku SKU` | Remove a line from a draft order |
| `purchase-order show ID` / `purchase-order list [--status STATUS] [--supplier-id ID]` | Show or list orders with ordered/received/outstanding quantities |
| `purchase-order send ID [--date DATE] [--expected DATE]` | Send a draft; expected defaults to sent plus the longest lead time |
| `purchase-order cancel ID --reason TEXT [--date DATE]` | Cancel an order, or only the outstanding remainder of a part-received one |
| `purchase-order receive ID --line SKU:QTY... [--date DATE] [--location-id ID] [--notes TEXT]` | Record goods arriving (`GRN-000001`, …); partial receipts allowed, over-receipt refused, optional atomic put-away |
| `purchase-order receipts ID` | Goods receipts against an order |
| `goods-receipt show ID` / `goods-receipt list [--purchase-order-id ID]` | Show or list goods receipts |

See [purchasing.md](purchasing.md) for price snapshotting, receipt
conservation and the reorder arithmetic.

## Workshop

| Command | Purpose |
|---|---|
| `repair-order raise --sku SKU --quantity N --fault TEXT [--source hire\|inspection\|stock] [--hire-id ID] [--inspection-id ID] [--priority low\|normal\|high\|urgent] [--labour-rate AMOUNT] [--from-location-id ID] [--date DATE] [--notes TEXT]` | Raise an order (`RO-000001`, …) claiming damaged-pool units; `--from-location-id` must be quarantine |
| `repair-order list [--status STATUS] [--sku SKU]` / `repair-order show ID` | List or show orders (show includes parts) |
| `repair-order start ID [--date DATE]` / `await-parts ID` / `resume ID` | Lifecycle transitions |
| `repair-order reprioritise ID PRIORITY` | Change an open order's priority |
| `repair-order cancel ID --reason TEXT` | Cancel, releasing the pool claim and returning units to quarantine when possible |
| `repair-order add-part ID --sku SKU --quantity N [--unit-cost AMOUNT]` | Consume serviceable stock as a part (default cost: replacement cost) |
| `repair-order remove-part ID --sku SKU` | Return an unused part to stock |
| `repair-order labour ID --minutes N [--labour-rate AMOUNT]` | Log labour; a new rate reprices all minutes |
| `repair-order complete ID [--date DATE] [--labour-minutes N] [--to-location-id ID]` | Complete as repaired, atomically returning units to serviceable stock |
| `repair-order scrap ID --reason TEXT [--date DATE] [--labour-minutes N]` | Scrap the units, writing off owned and damaged stock |

## Maintenance

| Command | Purpose |
|---|---|
| `maintenance add --service KIND (--vehicle-id ID \| --equipment NAME) [--yard-id ID] [--safety-critical] [--interval-days N] [--interval-km N] [--last-done DATE] [--last-done-km N] [--next-due DATE] [--next-due-km N] [--notes TEXT]` | Add a service schedule; one active schedule per asset and kind |
| `maintenance list [--status active\|inactive] [--vehicle-id ID] [--safety-critical]` | List schedules |
| `maintenance show ID` | Show a schedule with its service records |
| `maintenance status ID active\|inactive` | Activate or deactivate a schedule |
| `maintenance service ID --date DATE --performed-by NAME [--odometer-km N] [--cost AMOUNT] [--notes TEXT]` | Record a completed service and reset next due from the actual date/reading |
| `maintenance records ID` | Service history for a schedule |
| `maintenance due [--as-of DATE] [--within-days N] [--within-km N] [--all]` | Overdue and soon-due services, overdue first |

A vehicle past a safety-critical service due date cannot be planned
for a job or delivery (`vehicle_maintenance_overdue`) — see
[workshop.md](workshop.md) for the exact boundaries.


## Crew safety: certification, permits, RAMS, incidents

| Command | Purpose |
|---|---|
| `certification-type add --code CODE --name NAME [--validity-months N] [--category TEXT] [--notes TEXT]` | Add a card type; omit validity for a card that never expires |
| `certification-type list [--status active\|inactive]` / `certification-type status CODE active\|inactive` | List types with cards held; deactivation refuses new grants |
| `certification-requirement add --code CODE [--job-kind KIND] [--role ROLE]` | Require a card for a job kind and/or role (omit either for "any") |
| `certification-requirement list [--job-kind KIND] [--role ROLE]` / `remove ID` | List or remove requirements |
| `certification-requirement install-standard` | Install the standard matrix (22 rows, idempotent) |
| `certification grant --member-id ID --code CODE --issued-on DATE [--expires-on DATE] [--issuer TEXT] [--reference TEXT] [--category TEXT]` | Grant a card; expiry computed from type validity unless printed date given |
| `certification renew ID --issued-on DATE [--expires-on DATE] [--issuer TEXT] [--reference TEXT] [--category TEXT]` | Renew as a new linked card; the old card keeps its dates |
| `certification revoke ID --reason TEXT [--date DATE]` | Revoke a card |
| `certification list [--member-id ID] [--crew-id ID] [--code CODE] [--status STATUS] [--as-of DATE]` / `show ID` | Cards with derived status: valid, expiring, expired, not_yet_valid, revoked |
| `certification eligibility --crew-id ID --job-kind KIND [--date DATE]` | May this crew do this job kind then? Gaps named per member, card and reason |
| `training record --member-id ID --title TEXT --completed-on DATE [--provider TEXT] [--expires-on DATE] [--result pass\|fail\|attended] [--code CODE]` | Record training; never grants a card by itself |
| `training list [--member-id ID] [--crew-id ID] [--result RESULT]` / `training expiring [--as-of DATE] [--within-days N]` | Training records and refresher expiry |
| `permit create --kind KIND --issued-on DATE [--expires-on DATE] (--hire-id ID \| --site-id ID \| --job-id ID) [--external-reference TEXT] [--issued-by TEXT]` | Create a pending permit (`PERMIT-000001`, …). Kinds: working_at_height, hot_work, lifting, electrical, confined_space, excavation, other |
| `permit list [--hire-id ID] [--site-id ID] [--job-id ID] [--kind KIND] [--status STATUS] [--as-of DATE]` / `show ID` | Permits with derived status (expired is derived) |
| `permit approve ID [--date DATE]` / `cancel ID --reason TEXT` / `revoke ID --reason TEXT` | Permit lifecycle; approving an expired permit is refused |
| `permit expiry [--as-of DATE] [--within-days N]` | Approved permits expired or expiring soon |
| `risk-assessment create --title TEXT --assessor NAME --assessed-on DATE [--hire-id ID] [--site-id ID] [--job-id ID] [--review-due-on DATE] [--supersedes-id ID] [--hazard NAME:L:S:RL:RS:CONTROLS]...` | Draft RAMS (`RAMS-000001`, …) with scored hazard rows |
| `risk-assessment list [--hire-id ID] [--site-id ID] [--job-id ID] [--status STATUS]` / `show ID` | Assessments with hazards, scores and bands |
| `risk-assessment hazard-add ID --hazard NAME:L:S:RL:RS:CONTROLS` / `hazard-remove ID HAZARD_ID` | Edit hazards while draft |
| `risk-assessment approve ID [--date DATE]` | Approve; approver must not be the assessor, extreme residual refused |
| `risk-assessment review ID --date DATE [--review-due-on DATE]` | Record a review of an approved assessment |
| `incident record --occurred-on DATE --severity SEVERITY --description TEXT --reported-by NAME [--reported-on DATE] [--hire-id ID] [--site-id ID] [--job-id ID] [--injured-member-id ID] [--injured-name TEXT] [--lost-time] [--lost-days N]` | Record an incident (`INC-000001`, …). Severities: near_miss, minor, moderate, major, fatal |
| `incident list [--severity S] [--status S] [--hire-id ID] [--site-id ID] [--job-id ID] [--from DATE] [--to DATE]` / `show ID` | Incidents with corrective actions |
| `incident status ID investigating\|closed [--root-cause TEXT] [--date DATE]` | Closing needs a root cause and no open actions |
| `corrective-action add --incident-id ID --description TEXT --owner NAME --due-on DATE` | Add an action |
| `corrective-action list [--incident-id ID] [--owner NAME] [--status S] [--as-of DATE]` / `overdue [--as-of DATE]` | Actions with derived overdue flags |
| `corrective-action complete ID [--date DATE] [--note TEXT]` / `cancel ID --reason TEXT` | Close an action |

Expiry is calendar months: a card is valid through the day before its
validity anniversary, with month-end clamping. Eligibility enforcement
starts when requirements exist; see [safety.md](safety.md) for the
standard matrix, scoring bands, start guards and grandfathering.

## Metrics

| Command | Purpose |
|---|---|
| `metrics [--as-of DATE]` | Operational snapshot: hires by status and units out, stock utilisation, overdue inspections and invoices, revenue invoiced/collected/credited/outstanding, quote funnel, job diary, customers/crews/vehicles and audit volume |

Metrics are derived from the live records on every run — there are no
cached counters. Utilisation is committed units over serviceable
stock (owned minus damaged minus lost) across all component lines;
overdue means strictly before `--as-of` (due today is not overdue).
Money fields are integer cents in JSON and decimal amounts in text.

## Reports and audit

| Command | Purpose |
|---|---|
| `report overdue [--as-of DATE]` | On-hire hires past their expected end, most overdue first |
| `report jobs-overdue [--as-of DATE]` | Live jobs past their scheduled date, most overdue first |
| `report summary` | Hire counts by status and units currently out |
| `report stock-by-location [--yard-id ID]` | What sits in every yard location, empty locations included |
| `report pick-list HIRE_ID` | Where to pull a draft or reserved hire's components from, with shortfalls |
| `report reconciliation [--sku SKU] [--discrepancies-only]` | Located quantities against the stock pools, per component and condition pool |
| `report ageing [--as-of DATE] [--customer-id ID]` | Open balances in current / 1-30 / 31-60 / 61-90 / 90+ day buckets past due date |
| `report overdue-invoices [--as-of DATE] [--customer-id ID]` | Unpaid invoices past their due date, most overdue first |
| `report exposure [--as-of DATE]` | Per-customer credit exposure: live hire value plus unpaid invoices, against the credit limit |
| `report reorder` | Components below their reorder point, with suggested quantities and cheapest supplier |
| `report suppliers` | Supplier spend, outstanding value and lead-time performance |
| `report purchase-order-ageing [--as-of DATE]` | Open purchase orders by age and overdue bucket, most overdue first |
| `report repair-queue [--as-of DATE]` | Open repair orders by priority and age |
| `report repair-turnaround [--from DATE] [--to DATE]` | Raised-to-completed days for finished repairs, by outcome and component |
| `report repair-vs-replacement [--only-exceeds] [--finished-only]` | Repair cost against replacement cost, worst ratio first |
| `report expiring-certifications [--as-of DATE] [--within-days N]` | Cards expired or expiring soon, soonest first |
| `report permit-expiry [--as-of DATE] [--within-days N]` | Approved permits expired or expiring soon |
| `report incident-rate [--from DATE] [--to DATE]` | Incident counts by severity/month and rates per 100k crew-hours (denominator stated; null without one) |
| `report overdue-actions [--as-of DATE]` | Corrective actions past their due date, most overdue first |
| `report revenue-monthly [--from DATE] [--to DATE]` | Issued revenue (ex-tax), tax and totals per month, empty months filled |
| `report revenue-customers [--from DATE] [--to DATE] [--limit N]` | Revenue per customer, largest first, share in basis points |
| `report revenue-categories [--from DATE] [--to DATE]` | Line revenue by component category (transport/manual under their kind) |
| `report cash-collection [--from DATE] [--to DATE]` | Invoiced vs collected vs credited vs outstanding per month |
| `report utilisation-series [--from DATE] [--to DATE]` | Units out and active hires per day |
| `report fleet-utilisation [--from DATE] [--to DATE]` | Per-component/category unit-days and utilisation basis points |
| `report crew-utilisation [--from DATE] [--to DATE] [--minutes-per-day N]` | Booked diary minutes per crew vs weekday capacity |
| `report vehicle-utilisation [--from DATE] [--to DATE] [--minutes-per-day N]` | Booked minutes per vehicle (jobs + delivery windows) |
| `report profitability [--from DATE] [--to DATE]` | Component revenue vs repair cost, margin over repair |
| `report quote-funnel [--from DATE] [--to DATE]` | Quote outcomes by sent month with conversion basis points |
| `report overdue-trends [--from DATE] [--to DATE]` | Overdue hires/invoices as they stood at each month end |
| `report stock-value` | Stock at replacement cost by pool and location |
| `audit list [--entity-type TYPE] [--entity-id ID] [--actor NAME] [--action ACTION] [--since DATE] [--until DATE] [--limit N]` | Most recent audit entries, newest first, filters combine |

Range reports default to 1 January this year through today. See
[reporting.md](reporting.md) for definitions and denominators.

## Compliance calendar

| Command | Purpose |
|---|---|
| `compliance add --kind KIND --title TEXT --owner NAME --due-on DATE [--recurrence-months N] [--warning-days N]` | Manual obligation (insurance, certification, maintenance, inspection, policy_review) |
| `compliance list [--kind KIND] [--owner NAME] [--status STATUS] [--due-before DATE]` | Obligations in due order with derived state |
| `compliance show ID` | One obligation |
| `compliance complete ID` | Complete; recurring obligations spawn the next occurrence from the due date |
| `compliance cancel ID --reason TEXT` | Cancel with a recorded reason |
| `compliance sync [--owner NAME]` | Project insurance/certification/maintenance/inspection expiries into the calendar, idempotently |
| `compliance calendar` / `report compliance-calendar` | Overdue, due-soon and later split |
| `report compliance-owners` / `report compliance-kinds` | Open/overdue/due-soon counts by owner or kind |
| `report compliance-months [--months N]` | Due counts by month, empty months filled |

See [compliance.md](compliance.md).

## Documents and settings

| Command | Purpose |
|---|---|
| `document hire-contract HIRE_ID [--format text\|html] [--output FILE] [--overwrite] [--date DATE]` | Hire contract summary: period, lines, rates, deposit |
| `document quote QUOTE_ID ...` | Quote document with validity, lines, tax and deposit |
| `document invoice INVOICE_ID ...` | Invoice document with lines, payments, credits and balance |
| `document delivery-note DELIVERY_ID ...` | Delivery/collection/transfer note with charge and proof |
| `document handover [--inspection-id ID \| --hire-id ID] ...` | Handover certificate from an inspection (default: hire's latest) |
| `document statement CUSTOMER_ID [--date DATE] ...` | Statement of account with running balance |
| `document handover-pack HIRE_ID ...` | Handover pack manifest: contract, certificate, RAMS and delivery notes with SHA-256 hashes, missing items stated |
| `settings list` / `settings get KEY` | Every setting / one setting, effective value and source |
| `settings set KEY VALUE` | Store an override (audited); money settings take a decimal amount |

Without `--output` a document prints and burns no number; saving
allocates a per-kind number, writes atomically `0600`, refuses
overwrite unless explicit, and is audited. `--json` prints the
document structure. See [documents.md](documents.md).

## Data: export, import, backup, restore

| Command | Purpose |
|---|---|
| `export list` | Exportable entities, their columns, and which are importable |
| `export json [--output FILE] [--overwrite]` | All core entities in one envelope (format/schema versions, exported-at, per-entity counts, lines nested). Actor required, audited; output files are `0600` and never silently replaced |
| `export csv ENTITY [--output FILE] [--overwrite]` | One entity as CSV in stable column order, formula-looking text guarded. Entities: customers, sites, components, hire_lines, hires, invoice_lines, invoices, quote_lines, quotes, crew_members, crews, vehicles, suppliers |
| `import ENTITY FILE [--format csv\|json] [--on-duplicate refuse\|skip\|update] [--dry-run]` | Import customers, components or suppliers. Dry run reports exactly what would happen and writes nothing; a real run applies good rows and reports bad ones by row number, exit 1 on any failure. Identity is name (customers/suppliers) or SKU (components); money fields are integer cents |
| `backup create [--output-dir DIR]` | Timestamped online backup plus manifest (schema version, row counts, SHA-256), both `0600`, audited |
| `backup list [--dir DIR]` | Backups in a directory with manifest and hash status |
| `backup verify PATH [--manifest FILE]` | Integrity, foreign keys, schema and manifest match as a report; exit 1 when verification fails |
| `backup restore PATH --to TARGET [--manifest FILE]` | Restore a verified backup to a new path, verified before and after |
| `backup restore PATH --to TARGET --overwrite --confirm-token TOKEN` | Overwrite an existing database; the old file is preserved as a pre-restore safety copy |
| `backup restore-token PATH --to TARGET` | Print the confirmation token binding that backup to that target |

See [data.md](data.md) for export shape, import semantics, the
restore confirmation design and sensitivity handling.

## Stocktake

| Command | Purpose |
|---|---|
| `stocktake create [--yard-id ID \| --location-id ID] [--blind] [--recount-threshold-units N] [--recount-threshold-value AMOUNT] [--notes TEXT]` | Open a stocktake over one location, one yard or every yard, snapshotting expected quantities. Overlapping live stocktakes are refused |
| `stocktake list [--status STATUS]` / `show ID` | Stocktakes, and one with lines and variances |
| `stocktake sheet ID` | The count sheet; blind counts hide expected quantities until review |
| `stocktake count ID --sku SKU --location-id ID --quantity N [--pool serviceable\|damaged]` | Record a count (actor is the counter); found stock becomes an expected-zero line |
| `stocktake submit ID` | Submit for review; every line must be counted, large variances flag for recount and the stocktake stays in counting |
| `stocktake recounts ID` | Lines awaiting a recount |
| `stocktake recount ID LINE_ID --quantity N` | Recount a flagged line; the recounter is never the original counter |
| `stocktake variance ID` | Variance per line valued at snapshotted replacement cost, with shrinkage/surplus/net totals |
| `stocktake approve ID` | Apply adjustments atomically; the approver must not have counted or submitted, and a stale snapshot is refused |
| `stocktake cancel ID --reason TEXT` | Cancel a live stocktake, changing nothing |

## Pricing

| Command | Purpose |
|---|---|
| `pricing list-create --name NAME [--valid-from DATE] [--valid-to DATE]` | Create a draft price list |
| `pricing lists [--status STATUS]` / `list-show ID` | Price lists, and one with its items |
| `pricing list-status ID draft\|active\|archived` | Move a list through its lifecycle; archived is frozen |
| `pricing item-set ID --sku SKU --weekly-rate AMOUNT [--reason TEXT]` | Set a component rate (history recorded) |
| `pricing item-remove ID --sku SKU [--reason TEXT]` | Remove a component rate |
| `pricing history [--sku SKU] [--price-list-id ID]` | Rate change history |
| `pricing customer ID [--tier TIER] [--discount-bp N] [--price-list-id ID \| --clear-price-list]` | Assign customer tier, discount and list |
| `pricing duration-discount --min-weeks N --discount-bp N [--label TEXT]` | Set a duration discount threshold |
| `pricing duration-discounts` / `duration-discount-remove --min-weeks N` | List / remove duration discounts |
| `pricing bulk-adjust --change-bp N [--price-list-id ID] [--dry-run] [--reason TEXT]` | Move rates by signed basis points; dry-run previews only |
| `pricing margin [--price-list-id ID]` | Weekly rate vs replacement cost, payback weeks |
| `pricing list-clone ID --name NAME` | Copy a list and its items into a new draft |
| `pricing list-validity ID [--valid-from DATE] [--valid-to DATE] [--clear-valid-from] [--clear-valid-to]` | Move a list validity window |
| `pricing resolve --customer-id ID --sku SKU [--weeks N] [--date DATE] [--weekly-rate AMOUNT]` | Preview a resolved rate, writing nothing |
| `pricing tiers` | Customers by pricing tier, discount/list coverage |

Hire and quote lines snapshot the resolved rate (explicit > customer
list > standard, then customer and duration discounts). See
[pricing.md](pricing.md). Hire variations: `hire extend`,
`hire vary-line`, `hire early-credit`, `hire variations`.

## Notifications

| Command | Purpose |
|---|---|
| `notify install-defaults` | Install standard templates (idempotent) |
| `notify templates [--status STATUS]` | List templates |
| `notify template-create --code CODE --body TEXT [--channel CHANNEL] [--subject TEXT]` | Create a template with `{variable}` placeholders |
| `notify template-retire CODE` | Retire a template |
| `notify list [--status STATUS] [--customer-id ID]` / `show ID` | The outbox |
| `notify render ID [--escape-html]` | Fill a queued notification from its template |
| `notify mark-sent ID` | Record delivery by a human or external tool |
| `notify cancel ID --reason TEXT` | Cancel a queued/rendered notification |
| `notify invoice-issued INVOICE_ID` | Queue the issued-invoice message |
| `notify dunning [--as-of DATE]` | Queue 7/14/30-day overdue reminders (idempotent) |
| `notify due-reminders [--as-of DATE] [--within-days N]` | Queue inspection/quote/delivery reminders |
| `notify ops-reminders [--as-of DATE]` | Queue stale timesheet/transfer, subcontractor-insurance and overdue cross-hire reminders (company email) |
| `notify contract-reminders [--as-of DATE]` | Queue 90/30/7-day framework contract expiry reminders (idempotent) |
| `notify preferences CUSTOMER_ID [--channel CHANNEL] [--opt-out\|--opt-in]` | Customer contact preferences |
| `notify summary` | Outbox counts by status, pending by channel |
| `notify queue --template CODE --customer-id ID --variables JSON` | Queue one notification by hand (preferences honoured) |
| `notify template-update CODE [--channel CHANNEL] [--subject TEXT] [--body TEXT]` | Edit an active template |

Standfast never sends; see [notifications.md](notifications.md).

## Labour, leave, planner and boards

| Command | Purpose |
|---|---|
| `crew member-add CREW_ID --name NAME [--role ROLE] [--hourly-rate AMOUNT] [--overtime-multiplier-bp N]` | Add a member with a pay rate |
| `crew member-rate MEMBER_ID --hourly-rate AMOUNT [--overtime-multiplier-bp N]` | Set a member's rate (history keeps its snapshot) |
| `crew members [--crew-id ID]` | Members with roles and rates |
| `timesheet create --member-id ID --week-start MONDAY` | Open a member's week |
| `timesheet crew-week --crew-id ID --week-start MONDAY` | Open draft sheets for a whole crew (skips reported) |
| `timesheet add-entry ID --date DATE --minutes N [--kind KIND] [--job-id ID]` | Record minutes; overtime auto-split at the `labour.overtime_threshold_minutes` setting (default 480 worked/day) |
| `timesheet remove-entry ID ENTRY_ID` | Delete an entry (draft/rejected only) |
| `timesheet submit ID` / `approve ID` / `reject ID --reason TEXT` / `pay ID` | Segregated lifecycle; approver is not the submitter |
| `timesheet list [--member-id ID] [--week-start MONDAY] [--status STATUS]` / `show ID` | Sheets with totals and entries |
| `timesheet payroll --week-start MONDAY [--out FILE] [--overwrite]` | Approved sheets as formula-guarded CSV (0600 file) |
| `leave request --member-id ID --kind KIND --from DATE --to DATE` | Request leave (no overlap with pending/approved) |
| `leave approve ID` / `reject ID --reason TEXT` / `cancel ID --reason TEXT` / `list` | Decide (not the requester); approval reports diary clashes |
| `availability add --member-id ID --date DATE --reason TEXT [--start HH:MM --end HH:MM]` | Mark unavailable, all day or part of it |
| `availability remove ID` / `list [--member-id ID] [--from DATE]` | Exceptions |
| `availability calendar --crew-id ID --week-start MONDAY` | One crew's week: who is away, what is booked |
| `planner slot --kind KIND --duration-minutes N --from DATE --to DATE [--crew-id ID \| --crew-size N] [--vehicle-id ID]` | Earliest window passing every diary check, or blockers per day |
| `planner suggest-crews --kind KIND --date DATE --start HH:MM --end HH:MM [--min-members N]` | Suggestible crews ranked least-booked, rejected with reasons |
| `board day [--date DATE]` / `board week --week-start MONDAY` | Jobs, deliveries, due inspections/permits/maintenance, crew away, transfers in transit |
| `report labour-cost [--group-by job\|hire\|customer\|week\|member] [--from DATE] [--to DATE]` | Approved/paid labour minutes and cost |
| `report design-variance [--hire-id ID]` | Actual crew minutes vs design estimate |
| `report hire-margin` | Invoiced revenue (ex-tax) vs approved labour cost per hire |
| `report leave-balance --year YYYY` | Approved leave days by member/kind, pending separate |

Approved leave and availability exceptions block job scheduling and
delivery driving, naming the member. See [labour.md](labour.md).

## Transfer orders

| Command | Purpose |
|---|---|
| `transfer create --from-yard-id ID --to-yard-id ID --line SKU:LOCATION_ID:QTY[:POOL] ...` | Plan a transfer (reserves nothing) |
| `transfer dispatch ID` | Pick lines into the in-transit pool (all-or-nothing) |
| `transfer receive ID --line-id ID --location-id ID --quantity N` | Shelve received units at the destination yard |
| `transfer variance ID --line-id ID --quantity N --reason TEXT` | Write off units that never arrive (lost pool) |
| `transfer cancel ID --reason TEXT` | Cancel a draft order |
| `transfer list [--status STATUS] [--from-yard-id ID] [--to-yard-id ID]` / `show ID` | Orders with lines and totals |
| `report transfer-ageing [--as-of DATE]` | Stock still in transit, by age and value |
| `report yard-summary` | Shelved units/value by pool and transit in/out per yard |
| `report fulfilment HIRE_ID` | Greedy multi-yard fulfilment plan with shortfalls |
| `transfer fulfil HIRE_ID --to-yard-id ID` | Draft transfer orders fulfilling a hire into one yard |
| `document transfer-note ORDER_ID [--format text\|html] [--output FILE]` | Transfer note document |
| `document framework-contract CONTRACT_ID [--format text\|html] [--output FILE]` | Framework contract summary with rebate tiers and pace |

See [transport.md](transport.md).

## Forecasting

| Command | Purpose |
|---|---|
| `forecast history SKU [--as-of DATE] [--weeks N]` | Weekly units-out history, zeros filled |
| `forecast component SKU [--horizon-weeks N] [--history-weeks N] [--window-weeks N]` | Point/interval forecast, exact decimals |
| `forecast backtest SKU [--holdout-weeks N] [--history-weeks N]` | Holdout MAPE/bias/coverage |
| `report stock-out-risk [--horizon-weeks N]` | Forecast peak vs fleet, ranked by risk |
| `report purchase-recommendations [--horizon-weeks N]` | Sized orders, MOQ, cost, order-by date |
| `report forecast-summary [--horizon-weeks N]` | Catalogue forecast by category |

See [forecasting.md](forecasting.md).

## Framework contracts and call-offs

| Command | Purpose |
|---|---|
| `contract create --customer-id ID --title TEXT --starts DATE --ends DATE [--min-spend AMOUNT] [--min-units N] [--price-list-id ID]` | Draft framework contract |
| `contract rebate-tier ID --threshold AMOUNT --rebate-bp N` / `rebate-tier-remove ID --threshold AMOUNT` | Rebate tiers (draft only) |
| `contract activate ID` / `terminate ID --reason TEXT` / `show ID` / `list [--status STATUS]` | Lifecycle; expired is derived |
| `contract spend ID --from DATE --to DATE` | Net ex-tax spend and units in a period |
| `contract commitment ID [--as-of DATE]` | Commitment pace vs time elapsed |
| `contract rebate-preview ID --from DATE --to DATE` | Preview a period rebate |
| `contract rebate-accrue ID --from DATE --to DATE` / `accruals ID` | Freeze a period rebate (once) |
| `contract rebate-credit ACCRUAL_ID --invoice-id ID [--issued-on DATE]` | Settle as a credit note |
| `contract spend-by-month ID` | Net spend per calendar month across the term |
| `contract renew ID --starts DATE --ends DATE [--title TEXT]` | Clone terms/tiers into a draft successor |
| `contract shortfall-invoice ID [--as-of DATE]` | Draft invoice for unmet minimum spend (after term, once) |
| `report contract-expiry [--within-days N]` | Contracts expiring soon or expired |
| `report rebate-liability` | Accrued uncredited rebates owed, by contract |
| `contract profitability ID [--from DATE] [--to DATE]` | Revenue, cost stack, accrued rebate and margin |
| `contract renewal ID [--as-of DATE]` | Renewal recommendation with reasons and thresholds |
| `contract profitability-list [--from DATE] [--to DATE]` / `cohorts [--by status|start_year|customer] [--as-of DATE]` | Margins worst first; grouped margins |
| `report contract-profitability` / `contract-cohorts` | The same as reports |
| `document contract-profitability ID` | Contract margin statement document |
| `call-off create --contract-id ID --required-from DATE --required-to DATE --line SKU:QTY ...` | Draft call-off |
| `call-off add-line ID --sku SKU --quantity N` / `remove-line ID --sku SKU` | Amend a draft call-off (last line stays) |
| `call-off place ID` / `fulfil ID` / `cancel ID --reason TEXT` / `list` / `show ID` | Fulfil creates a draft hire under the contract |

Hires, quotes and invoices accept `--contract-id`. See
[contracts.md](contracts.md).

## Fixed assets

| Command | Purpose |
|---|---|
| `asset create --kind KIND --name TEXT --acquired DATE --cost AMOUNT --life-months N [--residual AMOUNT] [--method straight_line\|reducing_balance] [--reducing-balance-bp N] [--vehicle-id ID] [--component-sku SKU] [--quantity N]` | Capitalise an asset |
| `asset show ID` / `list [--status STATUS] [--kind KIND]` | Register with schedule and entries |
| `asset depreciate --period YYYY-MM` | Post one month (idempotent, skips counted) |
| `asset depreciate-range --from YYYY-MM --to YYYY-MM` | Catch up month by month (max 60 months) |
| `asset capitalise-receipt RECEIPT_ID --sku SKU --life-months N [--residual AMOUNT]` | Capitalise a received batch at purchase cost (once) |
| `asset dispose ID --disposed-on DATE --proceeds AMOUNT --reason TEXT` | Dispose; gain/loss vs book value |
| `asset register-csv --path FILE [--as-of DATE] [--overwrite]` | Formula-guarded register CSV (0600) |
| `report book-value [--as-of DATE]` | Net book value by kind |
| `report depreciation-by-month [--year YYYY]` | Posted depreciation per month |
| `report depreciation-forecast [--from YYYY-MM] [--months N]` | Scheduled unposted depreciation |
| `report disposals --year YYYY` | Disposals with proceeds and gain/loss |

See [assets.md](assets.md).

## Insurance

| Command | Purpose |
|---|---|
| `policy create --kind KIND --insurer TEXT --policy-number TEXT --cover-limit AMOUNT --valid-from DATE --valid-to DATE [--excess AMOUNT] [--premium AMOUNT]` | Record a policy |
| `policy show ID [--as-of DATE]` / `list [--kind KIND] [--state STATE] [--as-of DATE]` | Policy with claims; derived state |
| `policy renew ID --valid-from DATE --valid-to DATE [--premium AMOUNT] [--cover-limit AMOUNT] [--excess AMOUNT]` | Next period as a new row |
| `policy cancel ID --reason TEXT` | Cancel (refused with open claims) |
| `claim notify --policy-id ID --occurred DATE --notified DATE --description TEXT --amount AMOUNT [--incident-id ID] [--hire-id ID] [--job-id ID]` | Notify a claim inside cover |
| `claim show ID` / `list [--status STATUS] [--policy-id ID]` | Claims |
| `claim assess ID` / `settle ID --settled-on DATE --amount AMOUNT [--excess AMOUNT]` | Assess; settle capped by claim/limit/excess |
| `claim reject ID --reason TEXT` / `close ID --closed-on DATE` | Reject; close settled/rejected |
| `report policy-expiry [--as-of DATE] [--within-days N]` | Expiring and lapsed policies |
| `report claims-ratio --year YYYY` | Settled vs premium by kind (basis points) |
| `report cover-check --kind KIND --value AMOUNT [--as-of DATE]` | Is a value covered |
| `report hire-cover HIRE_ID` / `job-cover JOB_ID` | Plant cover vs kit out |
| `notify policy-reminders [--as-of DATE]` | Queue 90/30/7-day and lapsed reminders |

See [insurance.md](insurance.md).

## Subcontractors and cross-hire

| Command | Purpose |
|---|---|
| `subcontractor create --name TEXT --trade TEXT [--day-rate AMOUNT] [--insurance-expires DATE] [--certification TEXT] [--certification-expires DATE]` | Record a firm |
| `subcontractor show ID` / `list [--status STATUS] [--trade TEXT]` | Firm with orders/invoices; expiry states |
| `subcontractor update ID [--day-rate AMOUNT] [--insurance-expires DATE] ...` | Rates and expiry dates |
| `subcontractor suspend ID --reason TEXT` | Suspend (refused with open orders) |
| `work-order issue --subcontractor-id ID --description TEXT --agreed-price AMOUNT --scheduled DATE (--job-id ID \| --hire-id ID)` | Agree a price; insurance gate |
| `work-order show ID` / `list [--status STATUS] [--subcontractor-id ID]` | Work orders |
| `work-order start ID --started DATE` / `complete ID --completed DATE` / `cancel ID --reason TEXT` | Sign-off segregated from issuer |
| `sub-invoice receive --work-order-id ID --their-reference TEXT --amount AMOUNT --received DATE --due DATE` | Record their invoice (one per order) |
| `sub-invoice match ID [--tolerance AMOUNT]` | Three-way match; variance recorded |
| `sub-invoice approve ID` / `pay ID --paid DATE` / `reject ID --reason TEXT` | Approval segregated from receipt |
| `report subcontractor-spend --year YYYY` | Committed/invoiced/approved/disputed/paid |
| `report subcontractor-expiry [--within-days N]` | Insurance/certification watch |
| `cross-hire create --supplier TEXT --sku SKU --quantity N --weekly-rate AMOUNT --from DATE --to DATE [--hire-id ID]` | Order kit from another firm |
| `cross-hire show ID` / `list [--status STATUS] [--sku SKU]` | Orders with cost and overdue state |
| `cross-hire receive ID --quantity N --received DATE` | Borrowed kit arrives |
| `cross-hire return ID --quantity N [--written-off N] --returned DATE` | Return, capped at uncommitted units |
| `cross-hire extend ID --to DATE --reason TEXT` | Extend the period with the owning firm (forward only) |
| `cross-hire cancel ID --reason TEXT` | Cancel with nothing on hand |
| `document work-order WORK_ORDER_ID [--format text\|html] [--output FILE]` | Subcontractor work order document |
| `document cross-hire-note ORDER_ID [--format text\|html] [--output FILE]` | Cross-hire note to the owning firm |
| `report cross-hire-margin` / `cross-hire-overdue` / `cross-hire-exposure` | Margin, overdue kit, owed by firm |

See [subcontractors.md](subcontractors.md).

## Dispatch and routes

| Command | Purpose |
|---|---|
| `grid set site\|yard ID --x METRES --y METRES` | Grid coordinates for routing (straight-line estimate) |
| `route plan --date DATE --yard-id ID --deliveries ID,ID [--vehicle-id ID] [--driver-id ID] [--start HH:MM]` | Draft route: nearest-neighbour + 2-opt sequence, load/window/hours checks |
| `route optimise --date DATE --yard-id ID --deliveries ID,ID --vehicles ID,ID [--start HH:MM]` | Exact best vehicle assignment (read-only, bounded search) |
| `route show ID` / `list [--date DATE] [--status STATUS]` | Route plans with stops and estimates |
| `route confirm ID` / `complete ID` / `cancel ID --reason TEXT` | Confirm refuses overload, missed windows, over-cap hours and diary clashes |
| `route replan ID --reason TEXT [--vehicle-id ID] [--driver-id ID] [--start HH:MM]` | Cancel and re-sequence as a fresh draft |
| `route board [--date DATE]` | Routes plus unrouted deliveries for the day |
| `fuel log --vehicle-id ID --date DATE --odometer-km N --litres DECIMAL --cost AMOUNT [--full-tank] [--notes TEXT]` | Record a fill; odometer rollback refused |
| `fuel list [--vehicle-id ID]` | Fuel fills |
| `report driver-hours [--date DATE]` | Driving plus service minutes vs the daily cap |
| `report fuel [--vehicle-id ID]` | Full-tank consumption and cost per km |
| `report fuel-monthly --year YYYY` | Fuel fills, volume and cost by month |

See [dispatch.md](dispatch.md).

## Site operations

| Command | Purpose |
|---|---|
| `induction record --site-id ID --member-id ID --inducted DATE --expires DATE --by NAME [--reference TEXT]` | Record a site induction |
| `induction show ID [--as-of DATE]` / `list [--site-id ID] [--member-id ID] [--as-of DATE]` | Inductions with derived state |
| `induction revoke ID --on DATE --reason TEXT` | Revoke an induction |
| `induction renew ID --expires DATE --by NAME` | Renew from the day after expiry, no gap |
| `induction check-crew --site-id ID --crew-id ID [--date DATE]` | Crew gaps for a site |
| `access register --site-id ID --kind key\|fob\|permit\|pass\|other --label TEXT` | Register a key/fob/pass |
| `access show ID` / `list [--site-id ID]` | Access items |
| `access issue ID --member-id ID --on DATE [--due-back DATE]` / `return ID --on DATE` / `lost ID --on DATE --reason TEXT` | Issue, return, report lost |
| `toolbox record --topic TEXT --presenter NAME --date DATE --attendees ID,ID [--site-id ID] [--job-id ID]` | Toolbox talk record |
| `toolbox show ID` / `list [--site-id ID] [--member-id ID]` | Talks with attendees |
| `diary add --site-id ID --date DATE --category CATEGORY --entry TEXT [--hire-id ID] [--job-id ID]` | Site diary entry |
| `diary list [--site-id ID] [--hire-id ID] [--category CATEGORY]` | Diary entries |
| `weather record --job-id ID --date DATE --condition CONDITION --lost-minutes N` | Weather delay with reschedule suggestion |
| `weather list [--job-id ID]` | Weather delays |
| `weather apply ID` | Move the job by the lost time (conflicts re-checked) |
| `snag raise --hire-id ID --title TEXT --on DATE [--severity minor\|major\|critical] [--due DATE] [--assigned-to TEXT]` | Raise a snag |
| `snag show ID` / `list [--hire-id ID] [--status STATUS]` | Snagging list |
| `snag start ID --on DATE` / `rectify ID --on DATE` / `verify ID --on DATE` / `reopen ID --on DATE` / `reject ID --on DATE --reason TEXT` | Rectification lifecycle; verifier differs from rectifier |
| `report induction-expiry [--as-of DATE] [--within-days N]` | Inductions expiring soon |
| `report access-overdue [--as-of DATE]` | Access items past due back |
| `report weather-delays --from DATE --to DATE` | Lost time by condition |
| `report snags [--as-of DATE]` | Snags by status/severity, overdue, oldest open |
| `report toolbox-attendance --from DATE --to DATE` | Talks per member, absent first |
| `document customer-pack CUSTOMER_ID [--date DATE] [--format text\|html] [--output FILE]` | Customer data pack (record only, never sent) |

See [sites.md](sites.md).

## Budgeting and job costing

| Command | Purpose |
|---|---|
| `budget create --name TEXT --start-month YYYY-MM [--months N] [--notes TEXT]` | Draft budget over whole months |
| `budget show ID` / `list [--status draft\|active\|closed]` | Budget with lines, allocations and totals |
| `budget line ID --category CATEGORY --month YYYY-MM --amount AMOUNT` | Set one category/month amount (draft only) |
| `budget spread ID --category CATEGORY --total AMOUNT` | Spread a total evenly, exact cents |
| `budget allocate ID --yard-id ID --bp N` | Yard cost-centre share (0 removes; total ≤ 10000) |
| `budget activate ID` / `close ID` | Activate freezes lines/allocations; close ends the period |
| `costing estimate (--hire-id ID \| --job-id ID) [--labour AMOUNT] [--transport AMOUNT] [--materials AMOUNT] [--other AMOUNT]` | Expected cost by element |
| `costing hire ID` / `costing job ID` | Estimated vs actual cost; hire margin with revenue basis |
| `report budget-variance ID` | Actuals vs budget per category/month, favourable flags |
| `report budget-forecast ID [--as-of DATE]` | Rolling forecast: elapsed actuals + remaining budget |
| `report budget-allocations ID` | Budget totals split across yard cost centres |
| `report costing-margin [--limit N]` | Hire margins, worst first |
| `document budget-variance ID [--date DATE] [--format text\|html] [--output FILE]` | Budget variance document (record only) |

See [budgeting.md](budgeting.md).

## Tenders

| Command | Purpose |
|---|---|
| `tender create --customer-id ID --title TEXT --deadline DATE [--estimated-value AMOUNT] [--win-probability-bp N] [--site-id ID]` | Record a bid opportunity |
| `tender show ID` / `list [--status STATUS] [--customer-id ID]` | Tender with checklist and bid assessment |
| `tender revise ID [--estimated-value AMOUNT] [--win-probability-bp N] [--deadline DATE]` | Revise estimate while live |
| `tender checklist-add ID --criterion TEXT --weight N` | Bid/no-bid criterion (weight 1–10) |
| `tender checklist-defaults ID` | Install standard criteria (idempotent) |
| `tender checklist-score ID --criterion TEXT --score N` | Score a criterion 0–5 |
| `tender submit ID [--submitted-on DATE]` | Mark submitted (not after deadline) |
| `tender decide ID --outcome won\|lost [--decided-on DATE] [--loss-reason TEXT]` | Record outcome; lost needs a reason |
| `tender withdraw ID` | Withdraw a live tender |
| `tender convert ID --valid-until DATE --hire-start DATE --hire-end DATE` | Create the draft quote pricing it (once) |
| `notify tender-reminders [--as-of DATE]` | Queue 14/7/1-day deadline reminders (record only) |
| `report tender-pipeline [--as-of DATE]` | Open tenders, gross and probability-weighted |
| `report tender-deadlines [--as-of DATE] [--within-days N]` | Open tenders due soon or overdue |
| `report tender-win-loss` | Win rate, calibration, loss reasons |
| `document tender-bid ID [--date DATE] [--format text\|html] [--output FILE]` | Tender bid summary document (record only) |

See [tenders.md](tenders.md).

## Kits and tagged units

| Command | Purpose |
|---|---|
| `kit create --code CODE --name TEXT [--description TEXT] [--discount-bp N]` | Define a kit (bundle) |
| `kit show ID` / `list [--status active\|retired]` | Kit with items, weight and replacement value |
| `kit update ID [--name TEXT] [--description TEXT] [--discount-bp N]` | Revise a kit (code never changes) |
| `kit status ID active\|retired` | Retire or reactivate |
| `kit item-set ID --sku SKU --quantity N` / `item-remove ID --sku SKU` | Set/remove one ingredient |
| `kit availability ID` | Whole kits buildable now, limiting SKUs named |
| `kit pick-list ID [--quantity N]` | What to pick, located stock and shortfalls |
| `kit apply-hire ID --hire-id H [--quantity N]` | Explode kits onto a hire at the kit discount |
| `kit apply-quote ID --quote-id Q [--quantity N]` | Explode kits onto a draft quote |
| `kit duplicate ID --code CODE [--name TEXT]` | Copy a recipe under a new code |
| `kit price-preview ID --customer-id C [--weeks N] [--quantity N] [--on-date DATE]` | Kit cost for a customer, saving shown |
| `report kit-returns --hire-id H` | Kit return completeness for a hire |
| `report kit-usage` | Kit applications, hires and quotes apart |
| `kit remove-hire --hire-id H --application-id A` | Undo one kit application on a draft hire |
| `report kit-availability-yards --kit-id ID` | Whole kits buildable per yard |
| `tag register --code CODE --sku SKU [--serial TEXT] [--location-id ID] [--notes TEXT]` | Name one pooled unit |
| `tag register-range --code-prefix TEXT [--start N] --count N --sku SKU` | Register a numbered run atomically |
| `tag show ID` / `list [--status STATUS] [--sku SKU]` | Unit with scan history / list units |
| `tag scan ID out\|in\|inspection\|damage\|lost\|found\|retire [--hire-id H] [--location-id L]` | Record a scan |
| `tag notes ID --notes TEXT` | Replace a unit's notes |
| `tag history [--code CODE] [--limit N]` | Recent scan events |
| `report tagged-missing [--as-of DATE]` | Units out past their hire's expected end |
| `report tagged-stale [--as-of DATE] [--stale-days N]` | In-yard units not scanned recently |
| `report tagged-summary` | Tag counts and pool reconciliation |
| `report tagged-labels [--status STATUS]` | Label-sheet rows |
| `report tagged-yards` | In-yard tagged units per yard |

See [kits.md](kits.md).

## Credit scoring

| Command | Purpose |
|---|---|
| `credit score CUSTOMER_ID [--as-of DATE]` | Payment-behaviour score with components |
| `credit snapshot CUSTOMER_ID [--as-of DATE]` | Persist a score snapshot |
| `credit snapshot-all [--as-of DATE]` | Snapshot every active customer |
| `credit history CUSTOMER_ID` / `trend CUSTOMER_ID` | Snapshot history / with score movement |
| `credit apply-recommended CUSTOMER_ID [--as-of DATE]` | Set limit to the recommended limit, audited |
| `report credit-watchlist [--as-of DATE]` | Low score, overdue now, or near limit |
| `report credit-bands` | Latest snapshot per customer counted by band |
| `notify credit-reminders [--as-of DATE]` | Queue watchlist and missing-tag reminders (record only) |

See [credit.md](credit.md).

## Hire-purchase

| Command | Purpose |
|---|---|
| `hire-purchase create --customer-id C --start DATE --term-months N --line SKU:QTY[:PRICE] [--line ...] [--deposit AMOUNT] [--rate-bp N]` | Draft agreement; unit price defaults to replacement cost |
| `hire-purchase list [--status STATUS] [--customer-id C]` / `show ID [--as-of DATE]` | List / show with schedule and payments |
| `hire-purchase add-line ID --sku SKU --quantity N [--unit-price AMOUNT]` / `remove-line ID --sku SKU` | Edit a draft's lines (schedule rebuilds) |
| `hire-purchase activate ID [--on DATE]` | Deposit paid + stock committed; full deposit completes at once |
| `hire-purchase cancel ID --reason TEXT [--on DATE]` | Cancel a draft; deposit taken is refund-due |
| `hire-purchase pay ID --kind deposit\|instalment --amount AMOUNT [--on DATE] [--method M]` | Record payment, oldest instalment first; overpayment refused |
| `hire-purchase default ID --reason TEXT [--as-of DATE] [--grace-days N]` / `reinstate ID [--as-of DATE]` | Mark defaulted in arrears / reinstate once cleared |
| `hire-purchase settlement-quote ID [--as-of DATE]` / `settle ID [--on DATE]` | Early-settlement figure with rebate / settle and transfer ownership |
| `hire-purchase repossess ID --reason TEXT [--damaged SKU:QTY] [--on DATE]` | Take back a defaulted agreement's units |
| `report hp-arrears [--as-of DATE]` / `hp-portfolio` / `hp-exposure` / `hp-due [--within-days N]` | Arrears ageing, book totals, per-customer exposure, upcoming dues |
| `document hp-statement ID` | Hire-purchase statement document |
| `notify hp-reminders [--as-of DATE]` | Queue monthly arrears reminders (record only) |

See [hire-purchase.md](hire-purchase.md).

## Waste, carbon and gate

| Command | Purpose |
|---|---|
| `environment stream-add --code CODE --name TEXT --category CAT [--hazardous] [--recyclable]` | Add a waste stream |
| `environment streams [--status STATUS]` / `stream-status CODE active\|retired` | List / retire or reactivate streams |
| `environment consign --stream CODE --carrier TEXT --destination TEXT --destination-type TYPE --weight-kg KG [--on DATE] [--yard-id Y] [--incident-id I] [--carrier-licence TEXT] [--transfer-note TEXT] [--cost AMOUNT]` | Record a consignment; hazardous needs licence + transfer note |
| `environment consignments [--stream CODE] [--status STATUS] [--from DATE] [--to DATE]` / `consignment ID` | List / show consignments |
| `environment void ID --reason TEXT [--on DATE]` | Void a consignment (kept, excluded from totals) |
| `report waste-summary [--from DATE] [--to DATE]` / `waste-monthly` | Diversion rate, hazardous weight, breakdowns / by month |
| `report carbon [--from DATE] [--to DATE]` | Estimated CO2e from logged fuel, factor stated |
| `gate enter --yard-id Y --kind vehicle\|visitor --subject TEXT [--at DATETIME] [--purpose P] [--company TEXT] [--vehicle-id V] [--member-id M] [--delivery-id D] [--job-id J] [--site-id S] [--host TEXT]` | Record entry; induction advisory in the result |
| `gate exit ID [--at DATETIME]` | Record exit |
| `gate on-site [--yard-id Y]` / `gate list [--yard-id Y] [--kind K] [--from DATETIME] [--to DATETIME]` | Who is on site now / movement history |
| `report gate-overstays [--at DATETIME] [--threshold-hours N]` / `gate-summary` | Overstays beyond threshold / counts and average dwell |

See [environment.md](environment.md).

## Order intake (EDI)

| Command | Purpose |
|---|---|
| `intake import FILE --source NAME [--format csv\|json] [--dry-run]` | Receive an order file; records valid/invalid/duplicate, never accepts (exit 1 on partial) |
| `intake batches [--source NAME]` / `batch ID` | List / show batches with their orders |
| `intake orders [--status STATUS] [--batch-id B]` / `order ID` | List / show intake orders |
| `intake accept ID` | Create the draft hire/quote for a pending order, atomically |
| `intake reject ID --reason TEXT` | Reject a pending order with a recorded reason |
| `intake accept-batch ID` | Accept every pending order in a batch (per-order outcomes) |
| `report intake-summary` / `intake-ageing [--as-of DATE]` | Decision rates by source / pending orders by days waiting |

See [intake.md](intake.md).

## KPI snapshots and saved reports

| Command | Purpose |
|---|---|
| `kpi definitions` | KPI keys, units and meanings |
| `kpi capture [--as-of DATE] [--replace]` / `capture-all` | Freeze headline KPIs for a day (idempotent per day) |
| `kpi list [--from DATE] [--to DATE]` / `show [--as-of DATE]` | Snapshot days / one snapshot (latest by default) |
| `kpi trend [--from DATE] [--to DATE] [--key KEY ...]` | Per-KPI series with first/last/delta |
| `kpi threshold-set KEY [--min N] [--max N]` / `threshold-clear KEY` / `thresholds` | Operator guardrails per KPI |
| `kpi alerts [--as-of DATE]` | Threshold breaches (exit 1 on breach) |
| `report kpi-trend` / `kpi-alerts` | Trend and alerts as reports |
| `report-builder catalogue` | Entities/columns a report may name (allowlist) |
| `report-builder create --name NAME (--spec-json JSON \| --spec-file FILE)` | Save a report definition |
| `report-builder list [--status STATUS]` / `show ID` / `history ID` | Definitions and their spec versions |
| `report-builder update ID (--spec-json JSON \| --spec-file FILE)` | Replace the spec (new version) |
| `report-builder archive ID` / `restore ID` | Retire / restore a definition |
| `report-builder run ID [--format text\|csv\|json] [--output FILE] [--overwrite]` | Run to text/CSV/JSON, truncation reported |

See [reporting-depth.md](reporting-depth.md).

## Webhooks, training and the local API

| Command | Purpose |
|---|---|
| `webhook subscribe --name NAME --url URL --event TYPE ... --secret-ref ENV_VAR [--max-attempts N]` | Subscribe to event types; secret stored as env-var reference only |
| `webhook subscriptions [--status STATUS]` / `subscription ID` | List / show subscriptions |
| `webhook pause ID` / `resume ID` | Pause (missed events stay missed) / resume at the audit head |
| `webhook sync` | Queue events from new audit rows, exactly once per subscription |
| `webhook dispatch [--limit N]` | Deliver due events, signed; the only sending command |
| `webhook events [--status STATUS] [--subscription-id ID]` / `event ID` | Outbox events and their attempts |
| `webhook retry ID` / `cancel ID --reason TEXT` / `test ID` | Requeue a dead letter / retire an event / queue a test event |
| `report webhook-delivery [--as-of DATE]` | Delivery health, backoff state and dead letters |
| `training course-add --code CODE --title TEXT [...]` / `courses` / `course CODE` / `course-status CODE STATUS` | Training course catalogue |
| `training session-add --course CODE --date DATE --start HH:MM --end HH:MM --capacity N [...]` / `sessions` / `session ID` / `session-cancel ID --reason TEXT` | Schedule and manage sessions |
| `training book --session-id ID --member-id ID` / `bookings --session-id ID` / `booking-cancel ID` | Book (waitlists when full), list, cancel (promotes the waitlist head) |
| `training complete ID --result MEMBER:pass\|fail\|attended\|no_show ... [--grant-certifications]` | Record results atomically; cards only when explicitly granted |
| `training matrix [--as-of DATE] [--warning-days N] [--crew-id ID]` | Member x required-card states |
| `report training-matrix` / `training-sessions` / `training-expiry` | Matrix, session fill, expiry forecast by card type |
| `document training-attendance SESSION_ID` | Attendance sheet for a completed session |
| `api methods` | The closed JSON-RPC method registry |
| `api serve [--host HOST] [--port N] [--token-file FILE] [--allow-non-loopback] [--max-body-bytes N]` | Serve the local API (loopback default, token required) |

See [webhooks.md](webhooks.md) and [api.md](api.md).

## Accounting, payroll and erection planning

| Command | Purpose |
|---|---|
| `journal accounts-install` / `accounts-list [--account-type TYPE] [--status STATUS]` | Standard chart of accounts / list |
| `journal accounts-add --code CODE --name TEXT --account-type TYPE --normal-balance debit\|credit` | Add a chart account |
| `journal derive [--through-date DATE]` | Derive balanced entries from invoices, payments, credit notes, HP, depreciation and paid pay runs (idempotent) |
| `journal list [--source-type TYPE] [--date-from DATE] [--date-to DATE]` / `show ID` | Journal entries with lines |
| `journal manual --entry-date DATE --memo TEXT --line CODE:debit:CENTS ...` | Post a manual balanced entry |
| `journal periods` / `period-lock --period-month YYYY-MM --reason TEXT` / `period-unlock ...` | Month locking; unlock needs a different actor |
| `journal export-csv --path FILE [--date-from DATE] [--date-to DATE] [--overwrite]` | Formula-guarded journal CSV (0600) |
| `report trial-balance [--as-of DATE]` / `account-ledger --account-code CODE` | Signed trial balance / account ledger with running balance |
| `report journal-summary` / `journal-unposted` | Entries by source/month; pending and locked-blocked derivation candidates |
| `payroll deductions-add --code CODE --name TEXT --kind bp\|flat [--rate-bp N] [--flat-cents N] [--cap-cents N]` | Configured deduction rule (no tax tables) |
| `payroll deductions-list [--status STATUS]` / `deductions-archive ID` | List / archive deduction rules |
| `payroll create --period-start DATE --period-end DATE --pay-date DATE` | Draft pay run from approved timesheets |
| `payroll list [--status STATUS]` / `show ID` | Pay runs with lines and deductions |
| `payroll approve ID` / `pay ID [--method METHOD] [--reference TEXT]` / `cancel ID --reason TEXT` | Segregated approval; pay marks timesheets paid; cancel frees them |
| `document payslip LINE_ID` | Member payslip with configured-deduction basis |
| `report payroll-ytd --year YYYY` / `payroll-deductions` / `payroll-unpaid` / `payroll-summary` | Paid YTD, deduction totals, unpaid approved sheets, run summary |
| `erection plan-add --name TEXT --planned-start DATE --planned-end DATE [--design-id ID] [--hire-id ID] [--site-id ID] [--crew-id ID]` | Draft erection plan |
| `erection step-add PLAN_ID --title TEXT --planned-start DATE --planned-end DATE --weight-bp N [--kind KIND] [--hold-point] [--crew-id ID] [--kit-id ID]` | Weighted sequenced step |
| `erection plan-list [--status STATUS] [--hire-id ID]` / `plan-show ID` | Plans with exact progress in basis points |
| `erection plan-activate ID` | Activate (step weights must sum to 10000bp) |
| `erection step-start ID` / `step-complete ID [--inspection-id ID] [--signoff-by NAME] [--delay-reason TEXT]` | Sequence-gated steps; hold points need inspection sign-off |
| `erection step-skip ID --reason TEXT` / `plan-complete ID` / `plan-cancel ID --reason TEXT` | Skip non-hold-point step; close plan |
| `report erection-progress` / `erection-delays` / `erection-hold-points` | Progress, late/overdue steps with reasons, outstanding hold points |

See [accounting.md](accounting.md), [payroll.md](payroll.md) and
[erection.md](erection.md).

## Component testing, fleet and service requests

| Command | Purpose |
|---|---|
| `testing regime-add --code CODE --name TEXT --kind KIND --method TEXT --interval-days N (--sku SKU \| --category CAT) [--sample-bp N]` | Test regime for a component or category |
| `testing regime-list [--status STATUS] [--category CAT]` / `regime-show ID` / `regime-retire ID` | List, show, retire regimes |
| `testing record --sku SKU --quantity-tested N --quantity-failed N --tester NAME [--regime-id ID] [--kind KIND --method TEXT] [--source-pool serviceable\|quarantine]` | Batch test; failures move to quarantine atomically |
| `testing list [--sku SKU]` / `show ID` | Batch test records |
| `document test-certificate ID` | Batch test certificate document |
| `report testing-due` / `testing-overdue` / `quarantine` / `testing-summary` | Due states, overdue, quarantine pool, summary |
| `fleet inspect --vehicle-id ID [--defect item\|severity\|description]...` | Vehicle inspection; result derived from severities |
| `fleet inspections [--vehicle-id ID] [--result pass\|fail]` / `defects [--vehicle-id ID] [--status STATUS] [--severity SEV]` | Inspections and defects |
| `fleet defect-link ID --maintenance-schedule-id ID` / `defect-rectify ID --rectified-by NAME` | Link defect to maintenance; rectify (clears out-of-service) |
| `fleet licence-add --member-id ID --category CAT --licence-number TEXT --issued-on DATE --expires-on DATE` | Driver licence record |
| `fleet licences [--member-id ID] [--status STATUS]` / `licence-revoke ID --reason TEXT` | List, revoke licences |
| `report vehicle-cost --period-start DATE --period-end DATE` | Fuel + maintenance + depreciation per vehicle |
| `report licences` / `vehicle-defects` / `inspection-age` | Licence states, open defects, inspection age |
| `request add --customer-id ID --kind KIND --title TEXT [--hire-id ID] [--priority P] [--sla-days N] [--extend-to-date DATE]` | Customer service request with frozen SLA |
| `request list [--status STATUS] [--kind KIND] [--customer-id ID]` / `show ID` | List, show requests |
| `request triage ID` / `convert ID [--scheduled-date DATE] [--job-kind KIND]` | Triage; convert to job or hire extension (once) |
| `request complete ID [--outcome-notes TEXT]` / `cancel ID --reason TEXT` / `reject ID --reason TEXT` | Close a request |
| `report request-ageing` / `request-ageing-summary` / `request-sla --period-start DATE --period-end DATE` | Ageing buckets and SLA attainment |

See [testing.md](testing.md), [fleet.md](fleet.md) and
[requests.md](requests.md).

## Simulation and audit analytics

| Command | Purpose |
|---|---|
| `scenario add --name TEXT [--price-change-bp N] [--demand-change-bp N] [--horizon-weeks N] [--history-weeks N]` | What-if scenario (changes in basis points) |
| `scenario list [--status draft\|archived]` / `show ID` / `archive ID` | List, show, archive scenarios |
| `scenario purchase-add ID --sku SKU --quantity N --unit-cost AMOUNT` / `purchase-remove ID --sku SKU` | Fleet-purchase lines on a draft scenario |
| `scenario run ID [--as-of DATE]` | Run and store a labelled projection; live data never mutated |
| `scenario runs [--scenario-id ID]` / `run-show ID` / `compare RUN_ID OTHER_RUN_ID` | Stored runs and headline deltas |
| `scenario clone ID --name TEXT` | Copy a scenario and its purchase lines (runs not copied) |
| `scenario sensitivity ID --steps=-1000,0,1000 [--as-of DATE]` | Project across price steps, storing nothing |
| `document simulation-summary RUN_ID` | Simulation run summary document (projection) |
| `notify audit-reminders [--as-of DATE]` | Queue segregation-finding and dormant-actor reminders (idempotent) |
| `audit actors [--since DATE] [--until DATE]` | Mutations per actor with share in basis points |
| `audit heatmap [--since DATE] [--until DATE]` | Mutations per entity type per day |
| `audit segregation` | Same actor on both sides of a segregated pair |
| `audit dormant [--as-of DATE] [--days N]` | Actors, customers and components gone quiet |
| `audit summary [--as-of DATE]` | Headline audit numbers |

See [simulation.md](simulation.md).

## Stock optimisation, checklists and portal packs

| Command | Purpose |
|---|---|
| `optimise run [--as-of DATE] [--service-level-bp N] [--review-days N] [--history-weeks N] [--default-lead-days N]` | Safety-stock run from demand history (stored, reproducible) |
| `optimise list [--status draft\|applied\|archived]` / `show ID` / `summary ID` | Runs, component lines, headline numbers |
| `optimise capital ID` / `exposed ID` | Capital by supplier; lines below safety stock |
| `optimise apply ID` / `archive ID` | Draft purchase orders per supplier (once); archive |
| `checklist template-standard` / `template-add --code CODE --name TEXT` / `template-list` / `template-show ID` | Checklist templates (standard installs idempotently) |
| `checklist item-add ID --prompt TEXT --severity minor\|major\|critical [--guidance TEXT]` / `template-retire ID` | Template items; retire |
| `checklist start --template-id ID --hire-id ID [--started-on DATE]` | Start against an on-hire hire |
| `checklist list [--status STATUS] [--hire-id ID]` / `show ID` | Checklists with per-item results |
| `checklist result ID --sequence N --outcome pass\|fail\|na [--photo-path PATH] [--notes TEXT]` | Record one item (photo is a path only) |
| `checklist complete ID [--completed-on DATE]` / `abandon ID --reason TEXT` | Derive result, record inspection + defects; abandon |
| `checklist trend-items` / `trend-customers` / `trend-sites [--since DATE]` | Failure rates in basis points |
| `portal add --customer-id ID --name TEXT --sections hires,invoices --cadence weekly\|monthly\|quarterly --first-due-on DATE` | Scheduled customer pack (record only) |
| `portal list [--status STATUS] [--customer-id ID]` / `show ID` / `due [--as-of DATE]` | Packs, generation log, due packs |
| `portal generate ID [--generated-on DATE]` | Generate document + manifest log; sends nothing |
| `portal pause ID` / `resume ID` / `archive ID` | Pack lifecycle |
| `notify portal-reminders [--as-of DATE]` / `checklist-reminders [--as-of DATE]` | Queue due-pack and stale-checklist reminders (idempotent) |

See [optimisation.md](optimisation.md), [checklists.md](checklists.md)
and [portal.md](portal.md).

## Scaffold tags, capacity planning and disputes

| Command | Purpose |
|---|---|
| `scaffold-tag add --hire-id ID --label TEXT --issued-on DATE` | Hang a tag (colour derived from inspections) |
| `scaffold-tag list [--status STATUS] [--kind green\|amber\|red] [--hire-id ID] [--site-id ID]` / `show ID` | Tags red-first; one tag with history |
| `scaffold-tag reassess ID [--as-of DATE]` / `reassess-all [--as-of DATE]` | Re-derive colours, append history |
| `scaffold-tag report [--as-of DATE]` / `retire ID --retired-on DATE [--reason TEXT]` | Colours + red tags named; take a tag down |
| `document scaffold-tag ID` | Printable tag card with assessment history |
| `capacity add --name TEXT [--as-of DATE] [--horizon-weeks N] [--growth-bp N]` | Snapshot locations, project stock exactly |
| `capacity list [--status STATUS]` / `show ID` / `overflow ID` | Plans, lines, overflow by yard |
| `capacity suggestions ID` / `apply ID` / `archive ID` | Rebalancing moves; draft transfers once; archive |
| `capacity compare ID OTHER_ID` | Line-by-line difference between two plans |
| `dispute open [--invoice-id ID] [--hire-id ID] --amount-cents N --reason TEXT --opened-on DATE` | Contest an exact amount; dunning pauses |
| `dispute list [--status STATUS] [--customer-id ID] [--invoice-id ID]` / `show ID` | Disputes; one with evidence |
| `dispute evidence ID --kind KIND --body TEXT` / `review ID` | Append evidence; move under review |
| `dispute resolve-credit ID --resolved-on DATE` / `resolve-writeoff ID --resolved-on DATE` | Segregated resolution issuing a credit note |
| `dispute reject ID --resolved-on DATE` / `withdraw ID --resolved-on DATE` | Balance stands; opener withdraws |
| `dispute ageing [--as-of DATE]` / `summary [--as-of DATE]` | Age buckets; outcomes and uphold rate |
| `document dispute ID` | Dispute record with evidence trail |
| `notify tag-reminders [--as-of DATE]` / `capacity-reminders [--as-of DATE]` / `dispute-reminders [--as-of DATE]` | Queue red-tag, overflow and ageing reminders (idempotent) |

See [tags.md](tags.md), [capacity.md](capacity.md) and
[disputes.md](disputes.md).

## Weather planning, subcontractor depth and disposal

| Command | Purpose |
|---|---|
| `weather-plan record --kind observation\|forecast --valid-date DATE --condition CONDITION --wind-kmh N --gust-kmh N [--rain-mm N] [--site-id ID] [--source TEXT]` | Record weather by hand; supersedes the active record |
| `weather-plan list [--kind KIND] [--status STATUS] [--site-id ID] [--date-from DATE] [--date-to DATE]` / `show ID` | Weather records with threshold breaches |
| `weather-plan for-date --on-date DATE [--site-id ID] [--kind KIND]` | Applicable record; unknown is not safe (exit 1) |
| `weather-plan risk --date-from DATE --date-to DATE` | Scheduled jobs with derived weather risk |
| `weather-plan postpone JOB_ID [--horizon-days N]` / `apply-postpone JOB_ID [--horizon-days N]` | Suggest / apply first clear forecast date |
| `weather-plan lost-time --date-from DATE --date-to DATE` | Delay minutes beside breach days |
| `weather-plan coverage [--as-of DATE] [--days N]` | Forecast coverage; gaps with jobs exit 1 |
| `subcontractor rate-add --subcontractor-id ID --rate-kind day\|hour\|job --description TEXT --rate AMOUNT --valid-from DATE [--valid-to DATE]` | Framework rate with validity window |
| `subcontractor rates [--subcontractor-id ID] [--status STATUS] [--rate-kind KIND]` / `rate-retire ID` | List / retire framework rates |
| `subcontractor rate-lookup --subcontractor-id ID --rate-kind KIND --on-date DATE [--description TEXT]` | Rate covering a date, or explicit absence |
| `subcontractor issue-from-rate --subcontractor-id ID --rate-kind KIND --description TEXT --quantity N --scheduled-date DATE [--hire-id ID] [--job-id ID]` | Work order priced rate x quantity |
| `subcontractor capacity-set --subcontractor-id ID --capacity-date DATE --crews-available N` | State crews available |
| `subcontractor capacity --date-from DATE --date-to DATE` | Capacity beside issued work; overcommitment named |
| `subcontractor defect-raise --work-order-id ID --severity minor\|major\|critical --description TEXT --raised-on DATE` | Raise a defect |
| `subcontractor defect-resolve ID --resolved-on DATE --resolution TEXT` / `defects [--subcontractor-id ID] [--status STATUS] [--severity SEVERITY]` | Resolve / list defects |
| `subcontractor scorecard ID` / `preferred [--trade TEXT]` | 0-1000 scorecard; ranked preferred suppliers |
| `subcontractor rate-expiry [--as-of DATE] [--within-days N]` | Framework rates expiring or expired |
| `disposal create --title TEXT [--reserve AMOUNT]` / `list [--status STATUS]` / `show ID` | Draft lot; lots; one with items and bids |
| `disposal add-asset ID --asset-id ID` / `add-component ID --component-id ID --quantity N [--book-value AMOUNT]` / `remove-item ID --item-id ID` | Gather items in a draft lot |
| `disposal open ID --opens-on DATE --closes-on DATE` / `cancel ID --reason TEXT` | Open for bids; cancel draft/open |
| `disposal bid ID --bidder-name TEXT --amount AMOUNT --bid-on DATE` / `withdraw-bid BID_ID --reason TEXT` | Record bid (must beat highest); withdraw |
| `disposal award ID --awarded-on DATE` / `settle ID --settled-on DATE --payment-reference TEXT` | Segregated award; settlement money received |
| `disposal close-unsold ID --closed-on DATE` / `relist ID [--reserve AMOUNT]` / `report [--year YYYY]` | Unsold return; relist draft; proceeds/gain |
| `disposal ageing [--as-of DATE]` | Open lots past close; awarded awaiting settlement |
| `document disposal-lot ID` | Lot catalogue and sale record |
| `notify weather-reminders [--as-of DATE]` / `overcommit-reminders [--as-of DATE]` / `disposal-reminders [--as-of DATE]` | Queue risk, overcommitment and closing reminders (idempotent) |

See [weather.md](weather.md), [subcontractors.md](subcontractors.md)
and [disposal.md](disposal.md).

## Quality audits and customer onboarding

| Command | Purpose |
|---|---|
| `quality-audit schedule --title TEXT --scope-kind yard\|site\|customer\|process [--yard-id ID] [--site-id ID] [--customer-id ID] [--process-name TEXT] --auditor NAME --scheduled-on DATE --due-on DATE` | Schedule against exactly one scope |
| `quality-audit list [--status STATUS] [--scope-kind KIND] [--auditor NAME]` / `show ID` | Audits; one with findings and actions |
| `quality-audit start ID --started-on DATE` / `complete ID --completed-on DATE` / `close ID --closed-on DATE` / `cancel ID --reason TEXT` | Lifecycle; closure segregated, refused over open findings |
| `quality-audit finding-add ID --category TEXT --severity observation\|minor\|major\|critical --description TEXT [--requirement-ref TEXT] [--incident-id ID] [--defect-id ID]` | Raise a finding in progress |
| `quality-audit findings [--audit-id ID] [--status STATUS] [--severity SEVERITY]` | Findings across audits |
| `quality-audit action-add FINDING_ID --description TEXT --owner NAME --due-on DATE` | Assign a corrective action |
| `quality-audit action-complete ACTION_ID --completed-on DATE --completion-note TEXT` / `action-verify ACTION_ID --verified-on DATE --verification-note TEXT` / `action-cancel ACTION_ID --reason TEXT` | Complete; verify segregated; cancel |
| `quality-audit finding-close FINDING_ID --closed-on DATE --closure-evidence TEXT [--accepted]` | Close or accept (critical cannot be accepted) |
| `quality-audit overdue-actions [--as-of DATE]` / `summary [--as-of DATE]` / `trend --from DATE --to DATE` | Overdue work; position and rates; monthly trend |
| `report quality-audits [--as-of DATE]` / `quality-audit-trend [--from DATE] [--to DATE]` | Audit reports |
| `onboarding open --company-name TEXT --opened-on DATE [--credit-limit AMOUNT] [--payment-terms-days N] [--site-name TEXT]` | Open a case; no customer exists yet |
| `onboarding list [--status STATUS]` / `show ID` | Cases; one with checks and check status |
| `onboarding check ID --check-kind credit_check\|insurance_certificate\|site_survey --outcome pass\|fail\|waived --detail TEXT --checked-on DATE [--evidence-ref TEXT]` | Record a check; latest per kind counts |
| `onboarding approve ID --approved-on DATE` / `reject ID --rejected-on DATE --reason TEXT` / `withdraw ID --reason TEXT` | Segregated decision; opener withdraws |
| `onboarding activate ID --activated-on DATE` / `summary [--as-of DATE]` | Create customer and site atomically; funnel |
| `report onboarding [--as-of DATE]` | Onboarding funnel and check outcomes |
| `notify corrective-action-reminders [--as-of DATE]` / `onboarding-reminders [--as-of DATE]` | Queue overdue-action and stale-case reminders (idempotent) |

See [quality-audits.md](quality-audits.md) and
[onboarding.md](onboarding.md).

## Programmes, damage waivers and load checks

| Command | Purpose |
|---|---|
| `programme create --customer-id ID --title TEXT --starts-on DATE --target-end-on DATE` | Draft multi-site programme |
| `programme list [--status STATUS] [--customer-id ID]` / `show ID` | Programmes; one with phases and dependencies |
| `programme activate ID` / `complete ID --completed-on DATE` / `cancel ID --reason TEXT` | Lifecycle; completion refused over open phases |
| `programme phase-add ID --name TEXT --planned-start-on DATE --duration-days N [--site-id ID]` | Planned phase, end derived |
| `programme phase-reschedule ID --planned-start-on DATE [--duration-days N]` | Move a planned phase |
| `programme phase-start ID --actual-start-on DATE` / `phase-complete ID --actual-end-on DATE` / `phase-cancel ID --reason TEXT` | Phase actuals |
| `programme phase-link-hire ID --hire-id ID` / `phase-link-job ID --job-id ID` | Link executing hire/job, coherence-checked |
| `programme depend ID --depends-on-phase-id ID [--lag-days N]` / `undepend ID --depends-on-phase-id ID` | Dependencies; cycles refused |
| `programme critical-path ID` / `slippage [--as-of DATE]` / `timeline [--as-of DATE]` | Float and critical phases; forecast vs target; phases by site |
| `report programme-slippage [--as-of DATE]` / `programme-timeline [--as-of DATE]` | Programme slippage and timeline reports |
| `document programme ID` | Programme summary document |
| `waiver product-create --code CODE --name TEXT --rate-bp N [--excess AMOUNT] [--cap AMOUNT] [--aggregate-cap AMOUNT]` | Waiver product, bp of hire value |
| `waiver product-list [--status STATUS]` / `product-archive ID` | Products |
| `waiver attach --hire-id ID --product-id ID --attached-on DATE` | Attach cover, terms snapshot |
| `waiver list [--status STATUS] [--hire-id ID]` / `show ID` | Waivers; one with claims and remaining cover |
| `waiver claim ID --claim-on DATE --damage AMOUNT --description TEXT` | Exact excess/offset/customer split |
| `waiver cancel ID --cancelled-on DATE --reason TEXT` | Cancel unclaimed cover |
| `waiver income [--date-from DATE] [--date-to DATE]` / `report waiver-income` | Premiums, offsets, net, loss ratio |
| `waiver exposure` / `report waiver-exposure` | Remaining aggregate cover by customer |
| `document waiver ID` | Waiver certificate document |
| `load-check record --title TEXT --checked-on DATE --total-load-kg N --leg-count N --ground-bearing-kpa N --tie-duty-class light\|medium\|heavy --tie-count N --facade-area-m2 N --wind-speed-ms N --solidity-bp N [--design-id ID] [--proposed-spreader-side-mm N]` | Record a load check (estimating aid) |
| `load-check list [--design-id ID] [--overall-pass]` / `show ID` / `summary [--as-of DATE]` | Load checks; 90-day pass position |
| `report load-checks [--as-of DATE]` | Load check summary report |
| `document load-check ID` | Load check report document |
| `notify programme-reminders [--as-of DATE]` / `waiver-reminders [--as-of DATE]` / `load-check-reminders [--as-of DATE]` | Queue late-phase, exhausted-waiver and failed-check reminders (idempotent) |

See [programmes.md](programmes.md), [waivers.md](waivers.md) and
[load-checks.md](load-checks.md).

## Investigations and hire profitability

| Command | Purpose |
|---|---|
| `investigation open --incident-id ID --title TEXT --lead-investigator TEXT --opened-on DATE --due-on DATE` | Open the one live investigation for an incident |
| `investigation list [--status STATUS] [--incident-id ID]` / `show ID` | Investigations; one with evidence and recommendations |
| `investigation evidence ID --kind KIND --description TEXT --collected-by TEXT --collected-on DATE [--reference-path PATH]` | Append evidence (open investigations only) |
| `investigation conclude ID --concluded-on DATE --root-cause-category CATEGORY --root-cause-detail TEXT --findings-summary TEXT` | Conclude; needs evidence |
| `investigation recommend ID --description TEXT --owner TEXT --due-on DATE [--priority P]` / `recommendations [--status STATUS] [--owner TEXT]` | Recommendations |
| `investigation action RECOMMENDATION_ID --actioned-on DATE` / `reject RECOMMENDATION_ID --reason TEXT --rejected-on DATE` | Convert to a corrective action, or reject with reason |
| `investigation sign-off ID --signed-off-on DATE` / `cancel ID --cancelled-on DATE --reason TEXT` | Segregated sign-off; cancel while open |
| `investigation summary` / `root-causes` / `ageing` | Summary, category shares, ageing |
| `report investigations` / `root-causes` / `investigation-ageing` | The same as reports |
| `document investigation ID` | Investigation report document |
| `notify investigation-reminders [--as-of DATE]` | Queue overdue/undecided reminders (idempotent) |
| `costing profitability ID` | Full cost stack and margin for one hire |
| `costing margin-distribution` / `loss-making` / `customer-profitability` | Portfolio margin reports |
| `report margin-distribution` / `loss-making-hires` / `customer-profitability` | The same as reports |

See [investigations.md](investigations.md) and
[profitability.md](profitability.md).

## Approvals, data quality and rostering

| Command | Purpose |
|---|---|
| `approval create --subject-kind KIND --subject-id ID --title TEXT --step role:manager [--step named:jo] --requested-on DATE --expires-on DATE [--amount-cents AMOUNT] [--amount-bp BP]` | Open a chain over a purchase order, discount or credit limit |
| `approval list [--status STATUS] [--subject-kind KIND] [--requested-by TEXT] [--as-of DATE]` / `show ID` | Chains with expiry flags; one with its steps |
| `approval decide ID --decision approve|reject --decided-on DATE [--as-role ROLE]` | Decide the current step, segregated and in order |
| `approval apply ID --applied-on DATE` / `cancel ID --reason TEXT --cancelled-on DATE` / `expire [--as-of DATE]` | Apply once; requester cancels; sweep lapsed chains |
| `approval delegate --delegator TEXT --delegate TEXT --starts-on DATE --ends-on DATE [--subject-kind KIND]` / `delegations` / `revoke-delegation ID --reason TEXT --revoked-on DATE` | Dated, scoped delegation |
| `approval summary` / `queue` / `ageing` | Position and rate; who acts next; expiry buckets |
| `report approvals` / `approval-queue` / `approval-ageing` | The same as reports |
| `notify approval-reminders [--as-of DATE]` | Queue expiring-chain reminders (idempotent) |
| `data-quality rule-create --code CODE --name TEXT --check-kind KIND [--severity S] [--threshold-days N]` / `install-standard` | Create a rule; install the standard catalogue |
| `data-quality rules [--enabled] [--check-kind KIND]` / `rule-enable ID` / `rule-disable ID` | Rules; enable or disable (history kept) |
| `data-quality run --run-on DATE` / `runs [--limit N]` / `show-run ID` | Run enabled rules (exit 1 on error/critical); stored runs |
| `data-quality summary` / `trend [--limit N]` / `persistent [--runs N]` | Latest run; trend; entities flagged every run |
| `report data-quality` / `data-quality-trend` | The same as reports |
| `notify data-quality-reminders [--as-of DATE]` | Queue latest-run reminders (idempotent) |
| `roster pattern-create --code CODE --name TEXT --start-time HH:MM --end-time HH:MM [--break-minutes N]` / `patterns` / `pattern-retire ID` | Shift patterns |
| `roster period-create --name TEXT --starts-on DATE --ends-on DATE` / `periods` / `show ID` | Roster periods (max 92 days) |
| `roster assign ID --member-id ID --work-date DATE (--pattern-id ID | --rest)` / `unassign ASSIGNMENT_ID` | One assignment per member-day |
| `roster rotation ID --member-id ID --pattern-id ID --starts-on DATE --work-days N --rest-days N [--cycles N]` | Fill a work/rest cycle atomically |
| `roster validate ID` / `conflicts ID` / `fairness ID` | Rest rules; jobs and leave; hours distribution |
| `roster publish ID --published-on DATE` / `archive ID --archived-on DATE` | Segregated publish; archive |
| `report roster-fairness ID` / `roster-conflicts ID` | The same as reports |
| `document approval ID` / `data-quality ID` / `roster ID` | Approval chain, data-quality run and roster period documents |

See [approvals.md](approvals.md), [data-quality.md](data-quality.md)
and [roster.md](roster.md).

## Component lifecycle

| Command | Purpose |
|---|---|
| `lifecycle record --sku SKU --kind acquired|commissioned|refurbished|retired --quantity N --occurred-on DATE [--unit-cost-cents N] [--supplier-name TEXT]` | Append a chronological fleet event (audited; pools unmoved) |
| `lifecycle events [--sku SKU] [--kind KIND]` / `show --sku SKU` | Event history; one line's record |
| `lifecycle set-life --sku SKU --years N` | Expected service life (0 = unrecorded) |
| `lifecycle age-profile [--as-of DATE]` / `report lifecycle-age` | Lines by life status |
| `lifecycle remaining --sku SKU [--as-of DATE]` | Calendar and wear-adjusted remaining life |
| `lifecycle forecast [--as-of DATE] [--years N]` / `report lifecycle-forecast` | Replacement capital by year, exact cents |
| `lifecycle summary [--as-of DATE]` | Headline counts and capital at risk |
| `notify lifecycle-reminders [--as-of DATE]` | Queue replacement-due reminders (weekly dedupe) |
| `document lifecycle COMPONENT_ID` | Lifecycle statement document |

See [lifecycle.md](lifecycle.md).

## Competency matrix

| Command | Purpose |
|---|---|
| `competency requirement-set --role ROLE --course-code CODE --required-level N` | State a role's required level for a course (audited restate) |
| `competency requirements [--role ROLE]` / `requirement-remove ID` | List or remove requirements |
| `competency assess --member-id ID --course-code CODE --level N --assessed-on DATE --assessor NAME [--expires-on DATE] [--evidence TEXT]` | Append an assessment (history, never edited) |
| `competency assessments [--member-id ID] [--course-code CODE]` | Assessment history |
| `competency gaps [--as-of DATE]` / `report competency-gaps` | Member x requirement cells: met, below level, expired, missing |
| `competency expiry [--as-of DATE] [--within-days N]` / `report competency-expiry` | Load-bearing expiries by month, gap-creating flagged |
| `competency suggestions [--as-of DATE]` | One proposed draft session per course with unbooked gaps |
| `competency apply-suggestions --starts-on DATE [--start-time HH:MM] [--end-time HH:MM]` | Create draft sessions and book cohorts; skips named |
| `training session-add ... [--draft]` / `training session-publish ID` | Plan a session as draft; publish confirms the date |
| `notify competency-reminders [--as-of DATE]` | Queue gap-creating expiry reminders (weekly dedupe) |
| `document competency-statement MEMBER_ID` | Member competency statement document |

See [competency.md](competency.md).

## Yard safety audits

| Command | Purpose |
|---|---|
| `yard-audit schedule --yard-id ID --auditor NAME --scheduled-on DATE [--no-standard-checklist]` | Schedule an audit with the standard checklist |
| `yard-audit list [--yard-id ID] [--status STATUS]` / `show ID` | Audits; one audit with items and live score |
| `yard-audit start ID --started-on DATE` | Begin fieldwork |
| `yard-audit item-add ID --area AREA --check-text TEXT [--severity SEVERITY]` | Add a checklist item |
| `yard-audit item-answer ITEM_ID --outcome pass\|fail\|na [--hazard TEXT] [--action-owner NAME --action-due-on DATE]` | Answer a check; fails name the hazard |
| `yard-audit action-complete ITEM_ID --completed-on DATE` | Complete a corrective action |
| `yard-audit action-verify ITEM_ID --verified-on DATE` | Verify segregated from completer and auditor |
| `yard-audit complete ID --completed-on DATE` / `cancel ID --reason TEXT` | Freeze the score; or cancel with reason |
| `yard-audit actions [--as-of DATE]` / `report yard-audit-actions` | Unverified actions, overdue flagged |
| `yard-audit trend` / `report yard-audit-trend` | Frozen scores by yard and month |
| `yard-audit summary [--as-of DATE]` | Status, outcome, severity, pass rate, actions |
| `notify yard-audit-reminders [--as-of DATE]` | Queue overdue action reminders (weekly dedupe) |
| `document yard-audit AUDIT_ID` | Yard audit document |

See [yard-audits.md](yard-audits.md).

## Portal access, telematics and design library

| Command | Purpose |
|---|---|
| `portal grant-add --customer-id ID --contact-name NAME --contact-email EMAIL --sections hires,invoices --valid-from DATE --valid-to DATE` | Grant a contact portal sections for a window (record only) |
| `portal grant-list [--as-of DATE] [--status STATUS] [--state STATE]` / `grant-show ID` | Grants with derived state; one with its access log |
| `portal grant-check ID --sections hires [--as-of DATE]` | Check and log allowed/denied; denial is an answer |
| `portal generate ID --generated-on DATE [--grant-id ID]` | Generate honouring a grant; withheld sections named |
| `portal grant-revoke ID --reason TEXT --revoked-on DATE` | Revoke a grant with a reason |
| `portal grant-expiring [--as-of DATE] [--within-days N]` / `access-summary` / `access-log` | Expiring grants; per-grant counts; log rows |
| `notify portal-grant-reminders [--as-of DATE]` | Queue expiring-grant reminders (idempotent) |
| `document portal-grant GRANT_ID` | Grant letter with access log |
| `telematics ping-add --vehicle-id ID --recorded-at DATETIME --odometer-km N --latitude DEG --longitude DEG` | Record a ping, plausibility-checked |
| `telematics import FILE [--dry-run]` | Import tracker CSV; bad rows reported, good rows kept |
| `telematics list [--vehicle-id ID]` / `journeys` / `idle` | Pings; reconstructed journeys; idling minutes |
| `telematics summary [--as-of DATE] [--stale-days N]` | Ping coverage, staleness, odometer variance |
| `notify telematics-reminders [--as-of DATE]` | Queue stale-telematics reminders (idempotent) |

See [portal-access.md](portal-access.md), [telematics.md](telematics.md)
and the design library section of [design.md](design.md).

## Hire extension requests

| Command | Purpose |
|---|---|
| `hire-extension add --hire-id ID --requested-by NAME --requested-end DATE --reason TEXT [--requested-on DATE] [--expires-on DATE]` | Record a customer extension request with pricing snapshot |
| `hire-extension list [--status STATUS] [--state STATE] [--hire-id ID] [--customer-id ID] [--as-of DATE]` / `show ID` | Requests with derived expiry; one request |
| `hire-extension approve ID [--decided-on DATE] [--decision-reason TEXT]` | Approve segregated, with stock/credit rechecks |
| `hire-extension reject ID --decision-reason TEXT [--decided-on DATE]` | Reject segregated with a reason |
| `hire-extension withdraw ID --reason TEXT [--withdrawn-on DATE]` | Withdraw pending request (recorder only) |
| `hire-extension apply ID [--applied-on DATE]` | Apply approved request exactly once, rechecking stock/credit |
| `report extension-ageing [--as-of DATE]` / `extension-summary [--as-of DATE]` | Pending oldest first; counts, approval rate and exact-cent value |
| `notify extension-reminders [--as-of DATE]` | Queue pending/expired reminders (idempotent) |
| `document extension-request REQUEST_ID` | Request document with both rates and rechecks |

See [extensions.md](extensions.md).

## Pricing experiments

| Command | Purpose |
|---|---|
| `experiment add --name NAME --hypothesis TEXT --control-price-list-id ID --variant-price-list-id ID --allocation-bp BP --starts-on DATE --ends-on DATE [--salt TEXT]` | Record a pricing experiment |
| `experiment list [--status STATUS]` / `show ID` | Experiments; one with exact arm metrics |
| `experiment preview-assignment ID --customer-id ID` | Stated-hash bucket and arm, writing nothing |
| `experiment assign ID --customer-id ID` / `assign-all ID` | Assign one / every non-closed customer |
| `experiment start ID` / `cancel ID --reason TEXT` | Start a ready draft; cancel with a reason |
| `experiment preview-rate ID --component-id ID` | Both arms' rates, preview only |
| `experiment outcome ID --customer-id ID --revenue MONEY [--hire-id ID] [--recorded-on DATE]` | Record outcome on the assigned arm |
| `experiment conclude ID --decision adopt\|reject\|inconclusive --conclusion TEXT` | Segregated conclusion |
| `experiment apply ID` | Explicitly apply an adopted experiment exactly once |
| `report experiment-due [--as-of DATE]` / `experiment-summary [--as-of DATE]` | Past-window running experiments; counts and exact revenue by arm |
| `notify experiment-reminders [--as-of DATE]` | Queue due-for-conclusion reminders (idempotent) |
| `document experiment EXPERIMENT_ID` | Experiment document with arm metrics and decision |

See [experiments.md](experiments.md).

## Dismantle planning

| Command | Purpose |
|---|---|
| `dismantle add --hire-id ID --name NAME --planned-start DATE --planned-end DATE [--erection-plan-id ID] [--site-id ID] [--crew-id ID] [--vehicle-id ID]` | Record a plan with recovery snapshot |
| `dismantle list [--status STATUS] [--hire-id ID]` / `show ID` | Plans; one with steps and recovery variance |
| `dismantle step-add ID --kind KIND --title TEXT --weight-bp BP --planned-start DATE --planned-end DATE` | Add a strike step to a draft |
| `dismantle reverse-erection ID` | Strike steps reversing the erection sequence |
| `dismantle forecast ID --component-id ID --quantity N` | Set recovery forecast within issued |
| `dismantle activate ID` / `complete ID` / `cancel ID --reason TEXT` | Plan lifecycle gates |
| `dismantle step-start STEP_ID` / `step-complete STEP_ID [--delay-reason TEXT]` / `step-skip STEP_ID --reason TEXT` | Strike step lifecycle |
| `dismantle recovery ID --component-id ID --recovered N --damaged N --lost N` | Record recovery within issued |
| `report dismantle-recovery [--as-of DATE]` / `dismantle-summary [--as-of DATE]` | Variance worst first; counts and exact unit totals |
| `notify dismantle-reminders [--as-of DATE]` | Queue overdue-plan reminders (idempotent) |
| `document dismantle-plan PLAN_ID` | Plan document with sequence and variance |

See [dismantle.md](dismantle.md).

## Insurance renewal cases

| Command | Purpose |
|---|---|
| `renewal open --policy-id ID [--opened-on DATE] [--notes TEXT]` | Open a case against a live policy, due on its expiry |
| `renewal list [--status STATUS] [--policy-id ID] [--as-of DATE]` / `show ID` | Cases; one with its quotes |
| `renewal quote ID --insurer NAME --policy-number TEXT --cover-limit MONEY --valid-from DATE --valid-to DATE [--excess MONEY] [--premium MONEY]` | Record a quote starting after expiry |
| `renewal compare ID [--as-of DATE]` | Quotes against the expiring policy, exact deltas and gap days |
| `renewal accept ID --quote-id ID [--decided-on DATE]` | Segregated accept creating the successor policy atomically |
| `renewal decline ID --reason TEXT` / `lapse ID --reason TEXT` / `cancel ID --reason TEXT` | Recorded decisions; lapse only after due date |
| `renewal expiring [--as-of DATE] [--within-days N]` | Policies expiring with no open case or successor |
| `report renewal-ageing [--as-of DATE]` / `renewal-summary [--as-of DATE]` | Open cases worst first; counts and premium movement |
| `notify renewal-reminders [--as-of DATE]` | Queue cases due within thirty days (idempotent) |
| `document renewal-case CASE_ID` | Case document with quotes and decision |

See [renewals.md](renewals.md).

## Customer health

| Command | Purpose |
|---|---|
| `customer-health score ID [--as-of DATE]` | Exact score, band, components and weights |
| `customer-health snapshot ID [--as-of DATE] [--replace]` / `snapshot-all [--as-of DATE] [--replace]` | Freeze one / every non-closed customer's score |
| `customer-health trend ID` | Stored snapshots with exact deltas |
| `report health-watchlist [--as-of DATE] [--below-bp BP]` | Customers below the threshold, worst first |
| `notify health-reminders [--as-of DATE]` | Queue watchlist reminders (idempotent) |

See [customer-health.md](customer-health.md).

## Handover certificates

| Command | Purpose |
|---|---|
| `handover draft --hire-id ID [--tag-id ID] [--notes TEXT]` | Draft a certificate for a live hire |
| `handover issue ID --issuer-name NAME --issuer-role ROLE --receiver-name NAME --receiver-role ROLE [--issued-on DATE] [--accepted-on DATE]` | Issue gated on tag colour and latest inspection; expiry is the inspection due date |
| `handover list [--status STATUS] [--hire-id ID] [--as-of DATE]` / `show ID [--as-of DATE]` | Certificates with derived status and days to expiry |
| `handover live --hire-id ID [--as-of DATE]` | The hire's live certificate or stated absence |
| `handover expiring [--as-of DATE] [--within-days N]` | Issued certificates expiring in the window, soonest first |
| `handover revoke ID --reason TEXT [--revoked-on DATE]` | Revoke an issued certificate, record kept |
| `report handover-summary [--as-of DATE]` | Certificates by derived state and uncovered hires |
| `notify handover-reminders [--as-of DATE]` | Queue expiring/expired certificate reminders (idempotent) |
| `document handover-record CERTIFICATE_ID` | Signed certificate record with snapshot state |

See [handover.md](handover.md).

## Supplier performance

| Command | Purpose |
|---|---|
| `supplier-review scorecard SUPPLIER_ID` | Exact lead, quality and price legs with counts |
| `supplier-review ranking [--include-inactive]` / `report supplier-ranking` | Suppliers by derived score, unscored last |
| `goods-receipt rejects ID --line SKU:QTY --reason TEXT` | Record rejected quantities as quality evidence |
| `supplier-review open --supplier-id ID [--opened-on DATE] [--notes TEXT]` | Open a review, snapshotting the derived score |
| `supplier-review list [--status STATUS] [--supplier-id ID]` / `show ID` | Review cases; one with today's scorecard |
| `supplier-review decide ID --decision DECISION --reason TEXT [--decided-on DATE]` | Segregated decision: preferred, approved, watch or suspend |
| `supplier-review cancel ID --reason TEXT` | Cancel an open review with a reason |
| `report supplier-reviews` | Review counts, decisions and open cases |
| `report supplier-review-ageing [--as-of DATE]` | Open reviews by age bucket, oldest first |
| `notify supplier-review-reminders [--as-of DATE]` | Queue reviews open over thirty days (idempotent) |

See [supplier-performance.md](supplier-performance.md).

## Crew welfare and near misses

| Command | Purpose |
|---|---|
| `welfare check --member-id ID [--as-of DATE] [--window-days N] [--findings TEXT] [--notes TEXT]` | Snapshot a fatigue window, derive the band with exact weekly minutes |
| `welfare list [--status STATUS] [--band BAND] [--member-id ID]` / `show ID` | Checks; one with its actions |
| `welfare action-add --check-id ID --kind KIND --description TEXT --owner NAME --due-on DATE` | Raise an action on an open check |
| `welfare action-done ID --evidence TEXT [--completed-on DATE]` / `action-cancel ID --reason TEXT` | Settle an action, segregated from its raiser |
| `welfare complete ID [--completed-on DATE]` / `cancel ID --reason TEXT` | Segregated completion once actions settle |
| `near-miss log --occurred-on DATE --category CATEGORY --severity SEVERITY --description TEXT [--site-id ID] [--member-id ID] [--welfare-check-id ID] [--immediate-action TEXT]` | Log a near miss for segregated review |
| `near-miss list [--status STATUS] [--severity SEVERITY] [--category CATEGORY]` / `show ID` | Near misses |
| `near-miss review ID --review-notes TEXT [--reviewed-on DATE] [--close]` | Segregated review, or close with notes |
| `report welfare-summary [--as-of DATE]` | Open bands, overdue actions, unchecked crew |
| `notify welfare-reminders [--as-of DATE]` / `near-miss-reminders [--as-of DATE]` | Queue high-band / serious near-miss reminders (idempotent) |

See [welfare.md](welfare.md).

## Independent design checks

| Command | Purpose |
|---|---|
| `design-check open --design-id ID --checker NAME [--requested-on DATE] [--notes TEXT]` | Open a check; checker must not be the designer |
| `design-check list [--status STATUS] [--design-id ID] [--checker NAME]` / `show ID` | Checks; one with findings |
| `design-check finding-add --check-id ID --severity SEVERITY --category CATEGORY --description TEXT` | Raise a finding (named checker only) |
| `design-check finding-resolve ID --resolution TEXT [--accept] [--resolved-on DATE]` | Resolve, or accept a non-critical finding |
| `design-check decide ID --summary TEXT [--fail] [--decided-on DATE]` | Sign off or reject; verdict derived from open findings |
| `design-check cancel ID --reason TEXT` | Cancel an open check with a reason |
| `report design-check-summary [--as-of DATE]` | Open critical findings, stale checks, unchecked finals |
| `notify design-check-reminders [--as-of DATE]` | Queue stale design-check reminders (idempotent) |
| `document design-check-signoff CHECK_ID` | Sign-off record with findings and verdict |

See [design-checks.md](design-checks.md).

## Yard slotting

| Command | Purpose |
|---|---|
| `slotting frequency --yard-id ID [--as-of DATE] [--window-days N]` | Exact pick events and quantity per component |
| `slotting plan --yard-id ID [--as-of DATE] [--window-days N] [--notes TEXT]` | Suggest transfers covering pick shortfalls |
| `slotting list [--status STATUS] [--yard-id ID]` / `show ID` | Plans; one with lines |
| `slotting apply ID [--applied-on DATE]` | Apply as draft transfers, segregated from creator |
| `slotting archive ID` | Archive a draft plan |
| `report slotting-summary [--as-of DATE]` | Plans by status and draft suggestion volume |

See [slotting.md](slotting.md).
