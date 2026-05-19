"""Metrics sections for pricing experiments and dismantle plans.

Split from :mod:`standfast.analytics.metrics_yard` at the same
seam so neither module grows past the size cap; sections are
built with the same spec machinery.
"""

from __future__ import annotations

from standfast.analytics.metrics_operations import SectionSpec, build_section

_SPECS: dict[str, SectionSpec] = {
    "experiments": SectionSpec(
        "pricing_experiments",
        "SELECT (SELECT COUNT(*) FROM pricing_experiments"
        "   WHERE status = 'running' AND ends_on < ?) AS due_for_conclusion,"
        " (SELECT COUNT(*) FROM pricing_experiment_assignments) AS assignments,"
        " (SELECT COUNT(*) FROM pricing_experiment_assignments"
        "   WHERE arm = 'variant') AS variant_assignments,"
        " (SELECT COUNT(*) FROM pricing_experiment_outcomes) AS outcomes,"
        " (SELECT COALESCE(SUM(revenue_cents), 0)"
        "   FROM pricing_experiment_outcomes WHERE arm = 'variant')"
        "   AS variant_revenue_cents,"
        " (SELECT COALESCE(SUM(revenue_cents), 0)"
        "   FROM pricing_experiment_outcomes WHERE arm = 'control')"
        "   AS control_revenue_cents,"
        " (SELECT COALESCE(SUM(applied_customer_count), 0)"
        "   FROM pricing_experiments WHERE status = 'applied')"
        "   AS applied_customers",
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "dismantle": SectionSpec(
        "dismantle_plans",
        "SELECT (SELECT COUNT(*) FROM dismantle_plans"
        "   WHERE status = 'active' AND planned_end < ?) AS overdue_active,"
        " (SELECT COALESCE(SUM(issued_quantity), 0)"
        "   FROM dismantle_recovery_lines) AS issued_quantity,"
        " (SELECT COALESCE(SUM(forecast_quantity), 0)"
        "   FROM dismantle_recovery_lines) AS forecast_quantity,"
        " (SELECT COALESCE(SUM(recovered_quantity), 0)"
        "   FROM dismantle_recovery_lines) AS recovered_quantity,"
        " (SELECT COALESCE(SUM(damaged_quantity), 0)"
        "   FROM dismantle_recovery_lines) AS damaged_quantity,"
        " (SELECT COALESCE(SUM(lost_quantity), 0)"
        "   FROM dismantle_recovery_lines) AS lost_quantity,"
        " (SELECT COUNT(*) FROM dismantle_steps"
        "   WHERE status IN ('pending', 'in_progress') AND planned_end < ?)"
        "   AS overdue_steps",
        params=lambda as_of: (as_of.isoformat(), as_of.isoformat()),
    ),
}

experiments_section = build_section(_SPECS["experiments"])
dismantle_section = build_section(_SPECS["dismantle"])
