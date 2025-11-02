# Approval workflows

Approval chains (migration 57) put a segregated, ordered decision
in front of three closed subject kinds: `purchase_order`,
`price_discount` and `credit_limit`. One pending chain may exist
per subject. A chain snapshots what is being approved: a purchase
order chain derives its amount from the draft order total (a
mismatched amount is refused), a discount chain carries
`amount_bp` only, and a credit-limit chain carries an amount only.
Closed customers cannot be subjects.

## Steps, segregation and expiry

Steps are declared in order, 1 to 8 of them, each either a role
(`role:supervisor`, `role:manager`, `role:director`,
`role:finance`) or a named person (`named:jo`). Decisions happen
strictly in order: the requester never decides, no actor decides
two steps, and a role step records the role the decider stated
(`--as-role`). A rejection ends the chain. Deciding after the
expiry date is refused; `approval expire` sweeps lapsed pending
chains to `expired`, and listings derive `is_expired` and
`days_to_expiry` so a stale chain is visible before the sweep.
Only the requester may cancel, with a reason.

## Delegation

A named approver may delegate to another person for a date
window, optionally scoped to one subject kind, with a reason.
Overlapping live delegations from the same delegator (scope
aware) are refused. When a delegate decides a named step, the
step records `delegated_from`. Delegations are revoked by the
delegator or their creator, with a reason; history is kept.

## Applying and the purchase-order gate

An approved chain is applied exactly once, not before its
decision date. Applying a credit-limit chain sets the customer's
credit limit; a discount chain sets the customer's discount basis
points; a purchase-order chain records the unlock. Old and new
values are audited.

Sending a purchase order can be gated: set
`approvals.po_threshold_cents` above zero and any order at or
over the threshold needs the latest approved purchase-order chain
whose snapshotted amount covers the current total. A missing
chain and a stale (too-small) approval are distinct errors. The
default threshold of zero disables the gate.

## Reports and reminders

`approval summary` gives status counts and an approval rate in
basis points (`null` with the denominator stated when nothing
has been decided), `approval queue` groups pending chains by who
must act next, and `approval ageing` buckets pending chains by
days to expiry. `notify approval-reminders` queues one reminder
per expiring chain per week. Doctor checks chain/step coherence
and delegation overlap.
