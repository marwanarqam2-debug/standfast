# Component testing and quarantine

Batch testing proves the yard pool is fit to hire. A **test regime**
states what must be tested, how, and how often; a **batch test
record** states what was actually tested and moves the failed units
out of the hireable pool in the same transaction, so the record and
the stock can never disagree.

## Regimes

A regime targets exactly one component (by SKU) or one component
category. A component-specific regime shadows the category regime
for the same test kind. Test kinds are a closed list: `visual`,
`dimensional`, `load`, `proof`, `torque`, `electrical`, `other`.
Each regime carries a method, an interval in days, and a sample
size in basis points of the yard pool (default 10000, the whole
pool). At most one active regime exists per target and kind;
retiring a regime keeps its history.

```bash
python -m standfast --db yard.db --actor sam testing regime-add \
  --code VIS-TUBE --name "Visual tube inspection" --kind visual \
  --method "visual inspection for bends and corrosion" \
  --interval-days 180 --category tube
python -m standfast --db yard.db --actor sam testing regime-list --status active
python -m standfast --db yard.db --actor sam testing regime-show 1
```

## Batch tests and the quarantine pool

Recording a batch test draws units from the serviceable yard pool
(capped at what is actually available to test) or, for retests,
from quarantine. Failures move into the **quarantine pool**;
retest passes move back to serviceable. Quarantined units are
subtracted from availability everywhere — hire reservation, yard
reconciliation, stocktake floors and the doctor's pool coherence
check all count them — so a failed tube cannot be hired by
accident. The moves, the record and the audit row commit together
or not at all.

With `--regime-id` the kind and method come from the regime and
contradicting them is refused; without one, both are required for
ad-hoc tests outside a regime.

```bash
python -m standfast --db yard.db --actor sam testing record \
  --sku TUBE-48-3M --quantity-tested 100 --quantity-failed 3 \
  --tester pat --tested-on 2026-12-25 --regime-id 1
python -m standfast --db yard.db --actor sam testing list --sku TUBE-48-3M
python -m standfast --db yard.db --actor sam testing show 1
```

Each record gets a `TEST-` reference and can be rendered as a
batch test certificate document:

```bash
python -m standfast --db yard.db --actor sam document test-certificate 1
```

## Due and overdue

Due state is derived, never stored: the last test of the regime's
kind for that component, plus the interval. A component that has
never been tested under an active regime is due immediately. The
required sample is the yard pool (available plus quarantined)
times the regime's sample basis points, rounded up.

```bash
python -m standfast --db yard.db --actor sam report testing-due --as-of 2026-12-25
python -m standfast --db yard.db --actor sam report testing-overdue --as-of 2026-12-25
python -m standfast --db yard.db --actor sam report quarantine
python -m standfast --db yard.db --actor sam report testing-summary
```

Components due or overdue within 30 days queue an operations
reminder (record only, never sent; see
[notifications.md](notifications.md)). Test regimes and batch
tests are included in data export, the metrics snapshot carries a
testing section, and the doctor checks that every regime test
matches its regime's kind, method and target.
