# Damage waivers

A waiver product prices damage cover as basis points of hire
value, with an excess the customer still bears and optional
per-claim and aggregate caps. Attaching cover to a hire
snapshots the product terms, the hire value (the quoted hire
total over the planned period) and the premium, so editing or
archiving the product afterwards never rewrites sold cover.
One active waiver per hire; cover attaches while the hire is
draft, reserved or on hire.

```sh
standfast waiver product-create --code STD --name "Standard waiver" \
  --rate-bp 500 --excess 100.00 --cap 300.00 --aggregate-cap 400.00
standfast waiver attach --hire-id 1 --product-id 1 --attached-on 2027-01-04
standfast waiver claim 1 --claim-on 2027-01-10 --damage 500.00 \
  --description "bent tubes"
standfast waiver show 1
standfast waiver income
```

## Premium and claim arithmetic

Premium is hire value × rate / 10000, rounded half-up once, in
exact integer cents. A claim splits damage exactly into three
stated figures: excess applied first (up to the damage), then
the offset the waiver absorbs up to the per-claim cap and
whatever aggregate remains, then what the customer still pays.
The three always sum to the damage; damage inside the excess
offsets zero and says so. Nothing is clamped silently.

Cancelling cover is possible only with no claims; claimed
cover stands as sold. When aggregate cover is exhausted,
`notify waiver-reminders` queues a monthly internal reminder
(record only; nothing is sent).

## Income report and journal

`waiver income` (also `report waiver-income`) reports premiums,
offsets, net and loss ratio by product over an optional period.
Premiums count by attach date and offsets by claim date — a
cash-basis movement, stated on the report. Loss ratio is
`null` when no premium was written, never a fake zero.

Journal derivation posts each premium as Dr accounts receivable
/ Cr waiver income (4300) dated attachment, and each claim
offset as Dr waiver claims expense (5200) / Cr accounts
receivable dated the claim, reducing what the customer owes
for the damage.
