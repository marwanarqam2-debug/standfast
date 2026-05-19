"""Doctor checks for pricing experiments and dismantle plans.

Kept apart from :mod:`standfast.doctor` for the size cap; specs
use doctor's ``CheckSpec`` shape: name, counting SQL, ok detail,
problem detail with ``{n}``.
"""

from __future__ import annotations

CheckSpec = tuple[str, str, str, str]

EXPERIMENT_SPECS: tuple[CheckSpec, ...] = (
    (
        "experiment_assignment_coherence",
        "SELECT (SELECT COUNT(*) FROM pricing_experiment_assignments a"
        "   JOIN pricing_experiments e ON e.id = a.experiment_id"
        "   WHERE (a.bucket_bp < e.allocation_bp) != (a.arm = 'variant'))"
        " + (SELECT COUNT(*) FROM pricing_experiment_outcomes o"
        "   WHERE NOT EXISTS (SELECT 1 FROM pricing_experiment_assignments a"
        "     WHERE a.experiment_id = o.experiment_id"
        "       AND a.customer_id = o.customer_id AND a.arm = o.arm))"
        " + (SELECT COUNT(*) FROM pricing_experiments e"
        "   WHERE e.status = 'applied' AND e.applied_customer_count !="
        "     (SELECT COUNT(*) FROM pricing_experiment_assignments a"
        "       WHERE a.experiment_id = e.id AND a.arm = 'variant')) AS n",
        "assignment arms match buckets; outcomes sit on assigned arms;"
        " applied counts match variant assignments",
        "{n} experiment record(s) incoherent with bucket, arm or applied count",
    ),
    (
        "dismantle_recovery_coherence",
        "SELECT (SELECT COUNT(*) FROM dismantle_recovery_lines"
        "   WHERE forecast_quantity > issued_quantity"
        "      OR (recovered_quantity IS NOT NULL AND"
        "          recovered_quantity + damaged_quantity + lost_quantity"
        "            > issued_quantity))"
        " + (SELECT COUNT(*) FROM dismantle_plans p WHERE p.status = 'completed'"
        "     AND EXISTS (SELECT 1 FROM dismantle_recovery_lines r"
        "       WHERE r.plan_id = p.id AND r.recovered_quantity IS NULL))"
        " + (SELECT COUNT(*) FROM dismantle_plans p"
        "     WHERE p.status IN ('active', 'completed')"
        "       AND (SELECT COALESCE(SUM(weight_bp), 0) FROM dismantle_steps s"
        "             WHERE s.plan_id = p.id) != 10000) AS n",
        "recovery never exceeds issued; completed plans fully recorded;"
        " active weights sum to 10000bp",
        "{n} dismantle record(s) incoherent with issued units, recording or weights",
    ),
)
