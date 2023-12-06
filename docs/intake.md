# Order intake (EDI)

Framework customers and buying groups send orders as files.
Intake receives those files, validates every order, and records
what arrived. It never creates work by itself: acceptance is a
separate, explicit step that turns a pending order into a draft
hire or draft quote through the ordinary domain services, so
pricing, customer state and site rules are identical to a
hand-typed order. Nothing is reserved, sent or promised on import.

```bash
standfast intake import orders.json --source acme-edi
standfast intake import orders.csv --source acme-edi --dry-run
standfast intake orders --status pending
standfast intake accept 12
standfast intake reject 13 --reason "No capacity that week"
standfast intake accept-batch 3
standfast report intake-summary
standfast report intake-ageing
```

## File formats

JSON is `{"orders": [...]}` or a bare list. Each order:

```json
{
  "idempotency_key": "EDI-2026-0001",
  "kind": "hire",
  "customer_id": 3,
  "site_id": 7,
  "start_date": "2026-02-01",
  "end_date": "2026-02-15",
  "deposit_cents": 1000,
  "notes": "Gate B",
  "lines": [{"sku": "TUBE-48", "quantity": 100, "weekly_rate_cents": 180}]
}
```

- `kind` is `hire` or `quote`. Quote orders must carry
  `valid_until`; hire orders must not. A quote is priced with the
  settings tax rate snapshotted at acceptance.
- The customer is named by `customer_id`, by exact
  `customer_name` (case-insensitive, must match exactly one
  customer), or both — when both are sent they must agree.
- `weekly_rate_cents` is optional per line; without it the normal
  pricing resolution applies at acceptance. Money is integer
  cents, never decimal text, in both formats.
- Unknown fields are errors. A boolean is not an integer and
  `10.0` is not a quantity. Every problem found on an order is
  reported together, not one per round trip.

CSV has one row per order line, grouped by `idempotency_key`,
with exactly these columns:

```text
idempotency_key,kind,customer_id,customer_name,site_id,start_date,
end_date,valid_until,deposit_cents,notes,sku,quantity,
weekly_rate_cents
```

Header fields repeat on every row of an order and must agree; a
disagreement is an error on the order, never a silent pick.

## Idempotency and statuses

The sender's `idempotency_key` is the contract. Once a valid
order claims a key (`pending`, `accepted` or `rejected`), the
same key arriving again — the classic EDI retry — is recorded as
`duplicate` and can never be accepted twice. An order that
arrived `invalid` does not claim its key: correct the file and
resend under the same key.

Statuses: `pending` (valid, awaiting a decision), `accepted`
(linked to the draft hire/quote it created), `rejected` (with a
recorded reason), `duplicate`, `invalid` (with every validation
error stored). Batches record source, format, file name and the
SHA-256 of the exact content received.

Import exits `1` when any order is invalid or duplicate — a
partial answer the sender must act on — and `0` when every order
landed pending. `--dry-run` runs the identical validation against
the database and records nothing.

Accepting a batch decides each pending order in its own
transaction: one failure leaves that order pending (no half-built
hire) and does not block its neighbours; the result reports
per-order outcomes and exits `1` on any failure.

## Reports

`intake-summary` counts by status and source, with acceptance,
invalid and duplicate rates in basis points and stated
denominators (`null` when nothing has been decided).
`intake-ageing` buckets pending orders by days waiting — an
undecided EDI order is a customer who thinks they have booked
kit. Doctor flags orders pending over 30 days.
