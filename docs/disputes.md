# Customer disputes

A dispute pins an exact amount of an invoice (or a hire) as
contested. While it is open or under review, dunning for that
invoice pauses — chasing a customer for money they are formally
disputing is how accounts are lost — and the paused count is
reported in the dunning result, never silently dropped.

```sh
standfast dispute open --invoice-id 7 --amount-cents 40000 --reason "boards charged twice" --opened-on 2026-12-02
standfast dispute evidence 1 --kind customer_message --body "see photo"
standfast dispute review 1
standfast dispute ageing --as-of 2026-12-20
standfast dispute resolve-credit 1 --resolved-on 2026-12-05
```

## Opening

The customer is derived from the invoice or hire, so a dispute
cannot be filed against the wrong account; if both are given
they must agree. Against an issued invoice the amount may not
exceed the live balance, and the dispute date may not precede
the issue date. A hire-only dispute records a contested amount
before any invoice exists. Evidence (note, document path,
customer message, internal) appends while the dispute is live
and is never edited.

## Resolution

Resolution is segregated: whoever opened the dispute cannot
resolve it. Credit and write-off both issue a credit note for
the disputed amount on the linked invoice — write-off is
labelled as such in the credit note reason, so the balance
moves exactly once and is not left to be dunned. A hire-only
dispute resolves without a credit note because no invoice
balance exists to move. Rejection moves nothing and dunning
resumes, including stages missed while paused. Withdrawal is
the opener's alone. The doctor checks segregation and that
every linked credit note matches the disputed amount and
invoice.

Ageing reports open disputes in 0–7, 8–30, 31–60 and over-60
day buckets with exact contested totals; `dispute summary`
reports outcomes and the uphold rate in basis points over
decided disputes (`null` when none decided). `document dispute
ID` prints the contested amount with its evidence trail. Open
disputes queue internal reminders at 14 and 30 days (`notify
dispute-reminders`, record only). Disputes and evidence join
the JSON export, metrics, KPI snapshots (`open_dispute_cents`),
audit segregation reporting, and the API (`dispute.*`).
