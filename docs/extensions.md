# Hire extension requests

A customer asking to keep a scaffold longer is recorded before
anyone acts on it. The request separates asking, deciding and
applying, so the hire's expected end date never moves on the word
of whoever happened to take the call.

## Ask

`hire-extension add` records who at the customer asked
(`--requested-by`), the staff member recording it (the actor), the
requested end date, the reason and an optional expiry for the
request itself. Only draft, reserved and on-hire hires can be
extended, the requested end must be later than the current
expected end, and a hire may have only one pending request at a
time.

The request snapshots, at creation:

- the hire's current expected end;
- the extra chargeable weeks (whole weeks from the hire start,
  minimum one — extending inside the same chargeable week costs
  nothing extra);
- the weekly total at the hire lines' snapshotted rates and the
  exact extension charge in integer cents;
- what re-resolving today's price lists, customer discount and
  duration discount on the requested date would charge per week,
  with the variance in basis points (`null` when the snapshotted
  weekly total is zero).

The snapshotted rates are what an applied extension bills at.
The re-resolved figure is stated for the decision and printed on
the document; it is never silently substituted.

```bash
python -m standfast --db yard.db --actor sam hire-extension add \
  --hire-id 1 --requested-by "Jo at Acme" --requested-on 2026-01-12 \
  --requested-end 2026-02-02 --reason "brickwork overran"
python -m standfast --db yard.db hire-extension list --state pending
python -m standfast --db yard.db hire-extension show 1
```

## Decide

Approval and rejection are segregated: the decider must differ
from whoever recorded the request, in the service and in the
schema. Rejection needs a reason. A pending request past its
expiry is derived `expired` and cannot be decided late; record a
fresh request instead. The recorder — and only the recorder — may
withdraw a pending request, with a reason.

Approval re-runs two rechecks and refuses, naming the failure,
rather than approving an extension the yard cannot honour:

- **Credit**: the hire quoted to the requested end at its
  snapshotted rates, plus the customer's unpaid invoice balance,
  must fit the customer's credit limit (the same check reservation
  and direct extension enforce). Draft hires are not yet
  committed, so the check passes until reservation.
- **Stock**: availability is committed by hire status, not by
  date window, so keeping units longer cannot double-promise
  them. What it can do is keep units the fleet no longer
  physically covers, so every line's outstanding quantity is
  checked against the physical fleet — owned minus damaged, lost
  and quarantined, plus cross-hired units in hand — and any
  shortfall is named by SKU.

The outcomes are stored on the request at creation and refreshed
at decision, so the record shows what the decider saw.

## Apply

`hire-extension apply` moves the hire's expected end exactly
once, through the same variation path (and credit check) as a
direct extension, after re-running both rechecks — credit and
fleet may have moved since approval. If the hire's end has moved
since the request was recorded, the request is stale and refuses:
the date approved is the date applied, or nothing is. Applying
twice is refused by status.

```bash
python -m standfast --db yard.db --actor lee hire-extension approve 1 \
  --decided-on 2026-01-13 --decision-reason "site checked"
python -m standfast --db yard.db --actor lee hire-extension apply 1 \
  --applied-on 2026-01-14
```

## Reports, reminders and wiring

`report extension-ageing` lists pending requests oldest first
with derived expiry and days pending; `report extension-summary`
gives counts by status, expired-pending count, the approval rate
in basis points over decided requests (`null` when none are
decided), and pending/applied exact-cent value. Pending and
expired requests queue internal reminders (record only, never
sent), deduped per ISO week.

Extension requests are in data export (168 entities), the
metrics snapshot carries an extensions section, the
`extension_requests_pending` KPI freezes the pending count, the
doctor checks charge arithmetic and live-request coherence, the
`extension-request` document prints both rates and the recheck
outcomes, and the local API exposes `extension.*` methods.
