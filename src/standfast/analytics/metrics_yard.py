"""Metrics sections for testing, fleet, requests, training, simulation.

Split from :mod:`standfast.analytics.metrics_operations` at the
yard-operations seam so neither module grows past the size cap;
sections are built with the same spec machinery.
"""

from __future__ import annotations

from datetime import timedelta

from standfast.analytics.metrics_operations import SectionSpec, build_section

_SPECS: dict[str, SectionSpec] = {
    "testing": SectionSpec(
        "test_regimes",
        "SELECT (SELECT COUNT(*) FROM component_tests) AS batch_tests,"
        " (SELECT COALESCE(SUM(quantity_tested), 0) FROM component_tests)"
        "   AS units_tested,"
        " (SELECT COALESCE(SUM(quantity_failed), 0) FROM component_tests)"
        "   AS units_failed,"
        " (SELECT COALESCE(SUM(stock_quarantined), 0) FROM components)"
        "   AS units_quarantined,"
        " (SELECT COUNT(*) FROM component_tests WHERE tested_on >= ?)"
        "   AS tests_last_30_days",
        (
            "batch_tests",
            "units_tested",
            "units_failed",
            "units_quarantined",
            "tests_last_30_days",
        ),
        params=lambda as_of: ((as_of - timedelta(days=29)).isoformat(),),
    ),
    "fleet": SectionSpec(
        "vehicle_inspections",
        "SELECT (SELECT COUNT(*) FROM vehicle_defects WHERE status = 'open')"
        "   AS open_defects,"
        " (SELECT COUNT(*) FROM vehicle_defects WHERE status = 'open'"
        "   AND severity = 'critical') AS open_critical_defects,"
        " (SELECT COUNT(DISTINCT vehicle_id) FROM vehicle_defects"
        "   WHERE status = 'open' AND severity = 'critical')"
        "   AS vehicles_out_of_service,"
        " (SELECT COUNT(*) FROM driver_licences WHERE status = 'active')"
        "   AS licences_active,"
        " (SELECT COUNT(*) FROM driver_licences WHERE status = 'active'"
        "   AND expires_on >= ? AND expires_on <= ?) AS licences_expiring_90_days,"
        " (SELECT COUNT(*) FROM vehicle_inspections WHERE inspected_on >= ?)"
        "   AS inspections_last_7_days",
        (
            "open_defects",
            "open_critical_defects",
            "vehicles_out_of_service",
            "licences_active",
            "licences_expiring_90_days",
            "inspections_last_7_days",
        ),
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of + timedelta(days=90)).isoformat(),
            (as_of - timedelta(days=6)).isoformat(),
        ),
        status_column="result",
        base_key="by_result",
    ),
    "requests": SectionSpec(
        "service_requests",
        "SELECT (SELECT COUNT(*) FROM service_requests"
        "   WHERE status IN ('new', 'triaged', 'scheduled')) AS open_requests,"
        " (SELECT COUNT(*) FROM service_requests"
        "   WHERE status IN ('new', 'triaged', 'scheduled')"
        "   AND sla_due_on < ?) AS sla_breached_open,"
        " (SELECT COUNT(*) FROM service_requests WHERE status = 'completed'"
        "   AND completed_on <= sla_due_on) AS sla_met,"
        " (SELECT COUNT(*) FROM service_requests WHERE status = 'completed'"
        "   AND completed_on > sla_due_on) AS sla_missed,"
        " (SELECT COUNT(*) FROM service_requests"
        "   WHERE status IN ('new', 'triaged', 'scheduled')"
        "   AND priority = 'urgent') AS open_urgent",
        ("open_requests", "sla_breached_open", "sla_met", "sla_missed", "open_urgent"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "training": SectionSpec(
        "training_bookings",
        "SELECT (SELECT COUNT(*) FROM training_courses WHERE status = 'active')"
        "   AS active_courses,"
        " (SELECT COUNT(*) FROM training_sessions WHERE status = 'scheduled'"
        "   AND starts_on >= ?) AS upcoming_sessions,"
        " (SELECT COUNT(*) FROM training_bookings WHERE status = 'waitlisted')"
        "   AS waitlisted",
        ("active_courses", "upcoming_sessions", "waitlisted"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "simulation": SectionSpec(
        "simulation_scenarios",
        "SELECT (SELECT COUNT(*) FROM simulation_runs) AS runs,"
        " (SELECT COUNT(*) FROM simulation_runs WHERE as_of >= ?)"
        "   AS runs_last_30_days,"
        " (SELECT COUNT(*) FROM simulation_purchases) AS purchase_lines,"
        " (SELECT COALESCE(SUM(quantity * unit_cost_cents), 0)"
        "   FROM simulation_purchases) AS planned_purchase_cents",
        ("runs", "runs_last_30_days", "purchase_lines", "planned_purchase_cents"),
        params=lambda as_of: ((as_of - timedelta(days=29)).isoformat(),),
    ),
}

testing_section = build_section(_SPECS["testing"])
fleet_section = build_section(_SPECS["fleet"])
requests_section = build_section(_SPECS["requests"])
training_section = build_section(_SPECS["training"])
simulation_section = build_section(_SPECS["simulation"])
