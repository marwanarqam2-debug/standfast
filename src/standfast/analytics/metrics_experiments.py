"""Metrics sections for experiments, dismantle, renewals, health.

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
        " COALESCE(SUM(r.issued_quantity), 0) AS issued_quantity,"
        " COALESCE(SUM(r.forecast_quantity), 0) AS forecast_quantity,"
        " COALESCE(SUM(r.recovered_quantity), 0) AS recovered_quantity,"
        " COALESCE(SUM(r.damaged_quantity), 0) AS damaged_quantity,"
        " COALESCE(SUM(r.lost_quantity), 0) AS lost_quantity,"
        " (SELECT COUNT(*) FROM dismantle_steps"
        "   WHERE status IN ('pending', 'in_progress') AND planned_end < ?)"
        "   AS overdue_steps"
        " FROM dismantle_recovery_lines r",
        params=lambda as_of: (as_of.isoformat(), as_of.isoformat()),
    ),
    "renewals": SectionSpec(
        "insurance_renewal_cases",
        "SELECT (SELECT COUNT(*) FROM insurance_renewal_cases"
        "   WHERE status = 'open' AND due_on < ?) AS overdue_open,"
        " (SELECT COUNT(*) FROM insurance_renewal_cases"
        "   WHERE status = 'open'"
        "     AND due_on >= ? AND due_on <= date(?, '+30 days'))"
        "   AS due_30_days,"
        " (SELECT COUNT(*) FROM insurance_renewal_quotes) AS quotes,"
        " (SELECT COUNT(*) FROM insurance_policies p"
        "   WHERE p.status = 'active' AND p.valid_to >= ?"
        "     AND p.valid_to <= date(?, '+60 days')"
        "     AND NOT EXISTS (SELECT 1 FROM insurance_renewal_cases c"
        "       WHERE c.policy_id = p.id AND c.status = 'open')"
        "     AND NOT EXISTS (SELECT 1 FROM insurance_policies s"
        "       WHERE s.kind = p.kind AND s.id != p.id"
        "         AND s.valid_from > p.valid_to))"
        "   AS expiring_without_case",
        params=lambda as_of: (as_of.isoformat(),) * 5,
    ),
    "customer_health": SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM customer_health_snapshots)"
        "   AS snapshots,"
        " (SELECT COUNT(*) FROM customer_health_snapshots s"
        "   WHERE s.as_of = (SELECT MAX(as_of) FROM customer_health_snapshots"
        "     WHERE customer_id = s.customer_id)"
        "     AND s.band IN ('watch', 'at_risk')) AS latest_watch_or_worse,"
        " (SELECT COUNT(DISTINCT customer_id) FROM customer_health_snapshots)"
        "   AS customers_snapshotted",
    ),
}

SECTIONS = {name: build_section(spec) for name, spec in _SPECS.items()}
