# Subcontractors and cross-hire

Two ways the yard buys capacity it does not own: labour from
subcontractor firms, and kit hired in from other hire firms
(cross-hire). Both are gated and costed exactly.

## Subcontractors

```bash
standfast subcontractor create --name "Acme Scaffolds" --trade erect \
    --day-rate 250.00 --insurance-expires 2026-12-31 \
    --certification CISRS --certification-expires 2027-06-30
standfast work-order issue --subcontractor-id 1 \
    --description "erect north elevation" --agreed-price 1500.00 \
    --scheduled 2026-02-03 --hire-id 12
standfast work-order complete 1 --completed 2026-02-05   # not the issuer
standfast sub-invoice receive --work-order-id 1 \
    --their-reference INV-9 --amount 1500.00 \
    --received 2026-02-10 --due 2026-03-12
standfast sub-invoice match 1
standfast sub-invoice approve 1                          # not the receiver
standfast sub-invoice pay 1 --paid 2026-03-01
standfast report subcontractor-spend --year 2026
standfast report subcontractor-expiry --within-days 30
```

A firm whose insurance has lapsed — or was never recorded — cannot
take new work orders; the check is against the scheduled date, so
work booked beyond the expiry is refused at issue, not discovered
on the day. Suspending a firm is refused while work orders are
open.

A work order agrees a price against a job or a hire. The price is
frozen at issue: a variation is a new order, not an edited history,
because the invoice match depends on it. Completion sign-off is
segregated — whoever issued the order cannot sign it off, in the
service and in the schema.

Their invoice is matched three ways: agreed price, signed-off
completion, invoiced amount. `sub-invoice match` records the
variance in cents; work not signed off, or variance beyond
`--tolerance`, disputes the invoice with the reason stated instead
of quietly approving it. Only a matched invoice can be approved,
approval is segregated from receipt, and only an approved invoice
can be paid. One invoice per work order.

`report subcontractor-spend` keeps committed (agreed on orders
scheduled in the year), invoiced, approved-unpaid, disputed and
paid as separate numbers — they answer different questions and are
never netted. `report subcontractor-expiry` watches insurance and
certification dates, including unrecorded insurance.

## Framework rates, capacity and scorecard

```bash
standfast subcontractor rate-add --subcontractor-id 1 --rate-kind day \
    --description "two-person crew" --rate 450.00 --valid-from 2026-01-01
standfast subcontractor rate-lookup --subcontractor-id 1 --rate-kind day --on-date 2026-12-28
standfast subcontractor issue-from-rate --subcontractor-id 1 --rate-kind day \
    --description "two-person crew" --quantity 3 \
    --scheduled-date 2026-12-28 --hire-id 12
standfast subcontractor capacity-set --subcontractor-id 1 \
    --capacity-date 2026-12-28 --crews-available 2
standfast subcontractor capacity --date-from 2026-12-28 --date-to 2027-01-10
standfast subcontractor defect-raise --work-order-id 1 --severity major \
    --description "missing ties on level 3" --raised-on 2026-12-29
standfast subcontractor scorecard 1
standfast subcontractor preferred --trade erect
```

Framework rates (day, hour or job) carry a validity window;
overlapping windows for the same rate are refused, so the rate
covering a date has at most one answer. `issue-from-rate`
prices a work order at rate x quantity, exact cents, frozen at
issue like any agreed price, with the rate named on the order.
No covering rate refuses rather than guessing a price.

Capacity is a statement, not a booking: crews available per
firm per date, restated with audit. The calendar compares it
with issued and in-progress work orders scheduled that date
(each consuming one crew) and names overcommitment and
unstated capacity separately — unstated is neither zero nor
infinite. `notify overcommit-reminders` queues the
overcommitted firm/dates (record only).

Defects are raised against a work order with a severity and
resolved with a stated resolution. The scorecard is documented
arithmetic: 400 points for on-time completion (completed on
the scheduled date; the schema refuses earlier), 300 for the
defect record (open defects deduct 10/40/100 by severity,
resolved half), and 300 for invoice accuracy (absolute matched
variance against agreed prices, so over- and under-billing
cannot cancel). A leg with no data is `null` and the total is
`null` with the missing legs named — a firm with no history is
unscored, never zero or perfect. `preferred` ranks scored
active firms by score, then completed orders, then name, and
lists unscored firms apart.

Rates, capacity and defects join the JSON export, metrics, KPI
snapshots (`subcontractor_open_critical_defects`), doctor
rate-window checks and the API (`subcontractor.*`).

## Cross-hire

```bash
standfast cross-hire create --supplier "Rival Hire Co" --sku TUBE-48 \
    --quantity 10 --weekly-rate 6.00 --from 2026-02-02 --to 2026-02-16 \
    --hire-id 12
standfast cross-hire receive 1 --quantity 10 --received 2026-02-02
standfast component show TUBE-48
standfast cross-hire return 1 --quantity 9 --written-off 1 --returned 2026-02-16
standfast cross-hire extend 1 --to 2026-03-02 --reason "hire overran"
standfast document work-order 1
standfast document cross-hire-note 1
standfast report cross-hire-margin
standfast report cross-hire-overdue
standfast report cross-hire-exposure
```

Borrowed units never enter the owned pools: `stock_total`, damaged
and lost are untouched by every cross-hire operation. While
received and not yet returned or written off they join availability
through the distinct `cross_hired` column, so a hire can be
reserved against them while `owned_available` keeps the owned
shortfall visible — it goes negative exactly when borrowed kit is
covering committed hires.

Returning units to their owner is capped at the borrowed units not
needed to cover committed hires: you cannot send back kit that is
out on a customer's scaffold. Units damaged or lost while with us
are returned as `--written-off` and stay payable at replacement
cost. An order short-received and fully returned can be cancelled
for the balance; an order with kit on hand cannot.

Cost is received units x weekly rate x chargeable weeks (the same
one-week-minimum rule as hire billing). `report cross-hire-margin`
states margin only where an order is linked to a hire — revenue is
that hire's line for the component over its expected period — and
reports cost with margin null otherwise, rather than inventing
revenue. `report cross-hire-overdue` prices kit still on hand past
its return date; `report cross-hire-exposure` totals what is owed
to each lending firm.

Work orders and cross-hire orders both render as documents
(`document work-order`, `document cross-hire-note`) in text, HTML or
JSON, numbered on save like every other document. The day board
warns on overdue cross-hire and subcontractor insurance expiring
within 30 days; `notify ops-reminders` queues the same warnings to
the company email, once per expiry date or period end, so a renewal
or extension re-arms the reminder. The doctor flags any open work
order running beyond its firm's insurance.
