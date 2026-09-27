"""Metrics sections for experiments, dismantle, renewals, health,
welfare, design checks and slotting.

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
    "handovers": SectionSpec(
        "handover_certificates",
        "SELECT (SELECT COUNT(*) FROM handover_certificates"
        "   WHERE status = 'issued' AND expires_on < ?) AS expired_live,"
        " (SELECT COUNT(*) FROM handover_certificates"
        "   WHERE status = 'issued' AND expires_on >= ?"
        "     AND expires_on <= date(?, '+7 days')) AS expiring_7_days,"
        " (SELECT COUNT(*) FROM handover_certificates"
        "   WHERE status = 'issued' AND tag_kind = 'amber') AS amber_live,"
        " (SELECT COUNT(*) FROM hires h WHERE h.status = 'on_hire'"
        "   AND NOT EXISTS (SELECT 1 FROM handover_certificates hc"
        "     WHERE hc.hire_id = h.id AND hc.status = 'issued'"
        "       AND hc.expires_on >= ?)) AS on_hire_without_live",
        params=lambda as_of: (as_of.isoformat(),) * 4,
    ),
    "supplier_reviews": SectionSpec(
        "supplier_review_cases",
        "SELECT (SELECT COUNT(*) FROM supplier_review_cases"
        "   WHERE status = 'open'"
        "     AND opened_on <= date(?, '-30 days')) AS open_over_30_days,"
        " (SELECT COUNT(*) FROM supplier_review_cases"
        "   WHERE status = 'decided'"
        "     AND decision IN ('watch', 'suspend')) AS watch_or_suspend,"
        " (SELECT COALESCE(SUM(rejected_quantity), 0)"
        "   FROM goods_receipt_lines) AS rejected_quantity,"
        " (SELECT COALESCE(SUM(quantity), 0)"
        "   FROM goods_receipt_lines) AS received_quantity",
        params=lambda as_of: (as_of.isoformat(),),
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
    "welfare": SectionSpec(
        "welfare_checks",
        "SELECT (SELECT COUNT(*) FROM welfare_checks"
        "   WHERE status = 'open' AND fatigue_band = 'high') AS open_high_band,"
        " (SELECT COUNT(*) FROM welfare_checks"
        "   WHERE status = 'open' AND fatigue_band = 'watch') AS open_watch_band,"
        " (SELECT COUNT(*) FROM welfare_actions"
        "   WHERE status = 'open' AND due_on < ?) AS overdue_actions,"
        " (SELECT COUNT(*) FROM near_miss_log"
        "   WHERE status = 'open'"
        "     AND severity IN ('high', 'critical')) AS open_serious_near_misses,"
        " (SELECT COUNT(*) FROM crew_members m WHERE m.active = 1"
        "   AND NOT EXISTS (SELECT 1 FROM welfare_checks w"
        "     WHERE w.member_id = m.id"
        "       AND w.checked_on >= date(?, '-90 days')))"
        "   AS members_unchecked_90_days",
        params=lambda as_of: (as_of.isoformat(),) * 2,
    ),
    "design_checks": SectionSpec(
        "design_checks",
        "SELECT (SELECT COUNT(*) FROM design_check_findings"
        "   WHERE status = 'open' AND severity = 'critical')"
        "   AS open_critical_findings,"
        " (SELECT COUNT(*) FROM design_checks"
        "   WHERE status = 'open'"
        "     AND requested_on <= date(?, '-14 days')) AS open_over_14_days,"
        " (SELECT COUNT(*) FROM designs d WHERE d.status = 'final'"
        "   AND NOT EXISTS (SELECT 1 FROM design_checks c"
        "     WHERE c.design_id = d.id AND c.status = 'signed_off'))"
        "   AS final_designs_without_signoff",
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "slotting": SectionSpec(
        "slotting_plans",
        "SELECT (SELECT COUNT(*) FROM slotting_plan_lines l"
        "   JOIN slotting_plans p ON p.id = l.slotting_plan_id"
        "   WHERE p.status = 'draft') AS draft_lines,"
        " (SELECT COALESCE(SUM(l.quantity), 0) FROM slotting_plan_lines l"
        "   JOIN slotting_plans p ON p.id = l.slotting_plan_id"
        "   WHERE p.status = 'draft') AS draft_units,"
        " (SELECT COUNT(*) FROM slotting_plans"
        "   WHERE status = 'draft'"
        "     AND date(created_at) <= date(?, '-14 days')) AS draft_over_14_days",
        params=lambda as_of: (as_of.isoformat(),),
    ),
}

SECTIONS = {name: build_section(spec) for name, spec in _SPECS.items()}
