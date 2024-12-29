# Stock optimisation

Optimisation answers "how much of each component should we hold?"
from demand history, instead of a hand-set reorder point. A run
is a stored, reproducible calculation: the same history and the
same assumptions always produce the same lines, and applying a
run only ever creates **draft** purchase orders for a human to
review.

```sh
standfast optimise run --as-of 2026-03-02 --service-level-bp 9500
standfast optimise show 1
standfast optimise summary 1
standfast optimise capital 1
standfast optimise exposed 1
standfast optimise apply 1
```

## The arithmetic

Demand per component is the weekly hire demand over the history
window (default 26 weeks, the same history the forecast uses).
Mean and population variance are exact fractions; nothing is
rounded until a whole-unit answer is required.

- **Service level** is in basis points, 5000–9999 (95% = 9500).
  It maps to a z-value by linear interpolation over a documented
  table (80% → 0.842, 90% → 1.282, 95% → 1.645, 97.5% → 1.960,
  99% → 2.326, 99.5% → 2.576, 99.9% → 3.090, 99.99% → 3.719).
  Levels outside the table are refused, never extrapolated.
- **Lead time** per component is the cheapest supplier's lead
  days, or the run's default when no supplier prices it; each
  line states which source was used.
- **Safety stock** = ceil(z × σ × sqrt(lead weeks)), where σ is
  the weekly demand standard deviation. Constant demand has
  σ = 0 and therefore no safety stock — that is exact, not a
  rounding choice.
- **Cycle stock** = ceil(mean weekly demand × (lead + review
  days) / 7), covering demand while an order is in flight plus
  one review period.
- **Recommended holding** = safety + cycle stock. The reorder
  quantity is the shortfall against the current stock position
  (available + on order), rounded **up** to the supplier's
  minimum order quantity when one applies.
- **Capital required** prices the reorder quantity at the
  cheapest supplier price, or replacement cost when no supplier
  prices the component; each line states the cost source, and
  the summary splits capital by source so the estimate's soft
  part is visible.

Every run states its assumptions in the result. `optimise
exposed` lists lines whose current position is already below
safety stock — the components most likely to stock out before a
reorder could arrive.

## Applying a run

`optimise apply` creates one draft purchase order per supplier
for the lines that have one, in a single transaction, exactly
once: an applied run cannot be applied again. Lines with no
supplier are reported as unplaced, never silently dropped.
Draft orders go through the ordinary purchasing flow, so MOQ,
price snapshots and goods receipt behave as usual. A run that
will not be used can be archived; archived and applied runs
refuse further changes.

Optimisation runs and lines join the JSON export; the doctor
re-checks line arithmetic (recommended = safety + cycle, capital
= quantity × unit cost) on every stored run.
