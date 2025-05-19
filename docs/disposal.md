# Asset disposal lots

A disposal lot is a sale the yard runs itself: surplus assets
and component quantities gathered under a reserve price, bids
recorded as they arrive, award segregated from whoever created
the lot. Nothing moves while a lot is draft or open — assets
stay in service and components stay in stock until award — so
cancelling or closing unsold returns everything by doing
nothing, with no compensating entry to forget.

```sh
standfast disposal create --title "Surplus forklift" --reserve 800.00
standfast disposal add-asset 1 --asset-id 7
standfast disposal add-component 1 --component-id 3 --quantity 40 --book-value 120.00
standfast disposal open 1 --opens-on 2026-12-20 --closes-on 2026-12-27
standfast disposal bid 1 --bidder-name "Buyer Ltd" --amount 1100.00 --bid-on 2026-12-21
standfast disposal award 1 --awarded-on 2026-12-27
standfast disposal settle 1 --settled-on 2026-12-29 --payment-reference BANK-1042
standfast document disposal-lot 1
```

## Lots and items

An asset must be in service and cannot sit in two live lots.
Component quantities are checked against owned-available stock
not already promised to another live lot, and carry an
operator-stated book value (zero for scrap) because components
have no per-unit book value in the register — the system does
not invent one from replacement cost. Items can be added and
removed only while the lot is draft; an empty lot cannot open.

## Bids

Bids are recorded inside the lot window and must beat the
current highest active bid. A withdrawn bid stops counting but
stays on the record with its reason. The lot view always shows
the highest bid and whether the reserve is met.

## Award, gain/loss and settlement

Award happens on or after the close date, by someone other than
the lot creator, to the highest active bid, and only if it
meets the reserve; below reserve the lot closes unsold or is
relisted. Award is atomic: asset book values are refreshed
(depreciation may have posted since drafting), proceeds are
allocated across items by book value with largest-remainder
rounding so per-asset gains sum exactly to the lot gain, assets
are disposed through the asset register, and component stock is
deducted after rechecking availability and yard-location
reconciliation. The lot snapshots proceeds, book value, cost,
accumulated depreciation and gain/loss.

Settlement — the money arriving — is a separate stated step
with a payment reference. The journal derives from settled lots
only: Dr cash (proceeds), Dr accumulated depreciation, Cr fixed
assets at cost, and gain/loss to its own account, dated the
settlement date. Installing the standard chart adds the two
new system accounts (`fixed_assets`, `disposal_gain_loss`)
without overwriting yard edits. `disposal show` names the
derived journal entry once it exists.

Unsold lots relist as a fresh draft with items revalidated; if
an asset has since been disposed or stock has gone, the relist
refuses whole rather than quietly dropping items.
`disposal report` totals proceeds and gain/loss by status.

Disposal joins the JSON export (items nested under lots),
metrics, KPI snapshots (`disposal_awaiting_settlement_cents`),
doctor coherence checks, internal reminders
(`notify disposal-reminders`, record only), webhooks
(`disposal_lot.awarded`, `disposal_lot.settled`), documents
(`document disposal-lot ID`) and the API (`disposal.*`).
