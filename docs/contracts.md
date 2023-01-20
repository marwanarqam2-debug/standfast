# Framework contracts and call-offs

A framework contract wraps repeat business for one customer: a term,
committed minimum spend and/or units, an optional rate card (price
list), and rebate tiers.

```bash
standfast contract create --customer-id 1 --title "2026 framework" \
    --starts 2026-01-01 --ends 2026-12-31 --min-spend 50000.00 --min-units 2000
standfast contract rebate-tier 1 --threshold 10000.00 --rebate-bp 200
standfast contract rebate-tier 1 --threshold 25000.00 --rebate-bp 500
standfast contract activate 1
standfast hire create --customer-id 1 --contract-id 1 --start 2026-03-02 --expected-end 2026-03-30
standfast call-off create --contract-id 1 --required-from 2026-04-06 \
    --required-to 2026-04-20 --line TUBE-48-3M:200 --line BD-13:80
standfast call-off place 1
standfast call-off fulfil 1
```

## Lifecycle

Stored status is `draft` / `active` / `terminated`; **expired** is
derived from the term, so no sweep is needed for a contract to stop
being live. Rebate tiers are editable only while draft — changing
the rebate on a live contract would rewrite what accrued spend has
already earned. Termination needs a reason.

Hires, quotes and invoices link with `--contract-id`. New business
(hire/quote/call-off placement) requires the contract to belong to
the customer and be live on the start date; a manual invoice only
requires ownership, since it may bill work already done. An invoice
raised from a hire snapshots the hire's contract. Lines on a
contract hire or quote price through the contract rate card when one
is set — the contract is the more specific agreement — falling back
to the customer's list, then standard rates, with customer and
duration discounts applied as usual (see [pricing.md](pricing.md)).

## Spend and commitment

```bash
standfast contract spend 1 --from 2026-01-01 --to 2026-03-31
standfast contract commitment 1 --as-of 2026-03-31
standfast report contract-expiry --within-days 90
```

Spend is net ex-tax invoiced value: subtotals of issued invoices
linked to the contract and issued in the period, less credit notes
against those invoices whenever issued. Draft and void invoices
never count. Units are hire-line quantities on contract hires that
were reserved or beyond, starting in the period. The commitment
report puts spend/units basis points beside time-elapsed basis
points and calls the pace `ahead` or `behind`.

## Rebates

```bash
standfast contract rebate-preview 1 --from 2026-01-01 --to 2026-03-31
standfast contract rebate-accrue 1 --from 2026-01-01 --to 2026-03-31
standfast contract accruals 1
standfast contract rebate-credit 1 --invoice-id 42 --issued-on 2026-04-05
```

The tier earned is the highest threshold the period's net spend
reached; the rebate is that tier's basis points of net spend,
rounded half-up. Accruing freezes the period — it can be accrued
once (schema-enforced) and the period must lie inside the term.
Crediting settles an accrual once, as a credit note against a named
invoice under the same contract with enough balance. Later credit
notes against the period's invoices do not restate an accrual
already made; the freeze is deliberate and visible in the accrual
record.

## Call-offs

`draft -> placed -> fulfilled`, or `cancelled` with a reason.
Placing checks the contract is live for the required period.
Fulfilling creates a **draft** hire under the contract with the
call-off lines priced through the rate card, atomically; reserving
stock remains an explicit yard decision.


## Renewal, reminders and shortfall

`contract renew` clones terms, commitments, rate card and rebate
tiers into a new draft successor; the predecessor is untouched.
`notify contract-reminders` queues expiry reminders 90, 30 and 7
days out, once per stage, honouring opt-outs. After the term ends,
`contract shortfall-invoice` drafts one invoice for any unmet
committed minimum spend; it refuses early, refuses when the
commitment was met, and refuses a second shortfall invoice.
`contract spend-by-month` shows net spend per calendar month, and
`document framework-contract` renders the summary with tiers and
pace.
