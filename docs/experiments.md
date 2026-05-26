# Pricing experiments

A price change is tested before it is adopted. An experiment
names a control price list and a variant price list, a
hypothesis, an allocation in basis points and a window. Customers
are assigned to arms by a stated hash, outcomes are recorded
against the assigned arm, and the conclusion is segregated from
whoever created the experiment. Nothing is repriced silently:
assignment changes no price list, and only an explicit apply
after an adopt conclusion moves variant customers.

## Assignment

Assignment is deterministic and reproducible:

```
bucket = sha256("{salt}:{experiment_id}:{customer_id}")
         first 8 bytes, big-endian, mod 10000
arm    = variant when bucket < allocation_bp, else control
```

The salt is stored on the experiment, so the same customer always
lands in the same arm for the same experiment, and anyone can
recompute the bucket. `experiment preview-assignment` states the
bucket and arm while writing nothing. `experiment assign` records
one customer; `experiment assign-all` assigns every non-closed
customer and reports how many were already assigned. Closed
customers are refused, and a customer is assigned at most once
per experiment.

## Running

`experiment start` requires a draft experiment, both price lists
active and at least one assignment. While running,
`experiment outcome` records revenue in integer cents (and an
optional hire, which must belong to the customer) inside the
window; the arm is read from the assignment, never supplied, so
an outcome cannot be booked to the arm that looks better.
Unassigned customers are refused.

`experiment preview-rate` resolves a component's weekly rate
under both lists and labels the result preview only. Real rate
resolution for hires is untouched by an experiment until apply.

## Metrics

Each arm reports assigned customers, customers with an outcome,
outcome count, conversion in basis points (`null` over an empty
arm, never a faked zero), exact revenue in cents, and revenue
per assigned customer rounded half-up with the exact total and
denominator beside it. The variant conversion lift against
control is stated in basis points, or `null` when either arm is
empty.

## Conclude and apply

`experiment conclude` is segregated: the concluder must differ
from the creator, in the service and in the schema. The decision
is `adopt`, `reject` or `inconclusive`, with a written
conclusion. `experiment apply` works only on a concluded adopt
decision, requires the variant list still active, moves each
variant-arm customer's price list exactly once, and stores and
audits how many customers moved. Reject and inconclusive
experiments cannot be applied. Draft or running experiments can
be cancelled with a reason.

## Wiring

Experiments are in data export (168 entities), metrics and KPIs
(59), doctor coherence checks (94: assignment arms match the
stated hash, outcomes sit on assigned arms, applied counts match
variant assignments), a due-for-conclusion reminder template
(51, record only), the pricing-experiment document (38 kinds)
and local API methods (`experiment.*`). Reports:
`report experiment-due` and `report experiment-summary`.
