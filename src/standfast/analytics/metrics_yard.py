"""Metrics sections for testing, fleet, requests, training, simulation,
optimisation, checklists, portal packs, tags, capacity, disputes,
weather, subcontractor depth, disposal, quality audits,
onboarding, programmes, waivers, load checks and investigations.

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
        params=lambda as_of: ((as_of - timedelta(days=29)).isoformat(),),
    ),
    "optimisation": SectionSpec(
        "optimisation_runs",
        "SELECT (SELECT COUNT(*) FROM optimisation_runs WHERE status = 'draft')"
        "   AS draft_runs,"
        " (SELECT COUNT(*) FROM optimisation_runs WHERE status = 'applied')"
        "   AS applied_runs,"
        " (SELECT COALESCE(SUM(total_capital_cents), 0) FROM optimisation_runs"
        "   WHERE status = 'draft') AS draft_capital_cents,"
        " (SELECT COUNT(*) FROM optimisation_lines WHERE reorder_quantity > 0"
        "   AND purchase_order_id IS NULL) AS unapplied_reorder_lines",
    ),
    "checklists": SectionSpec(
        "checklist_inspections",
        "SELECT (SELECT COUNT(*) FROM checklist_inspections"
        "   WHERE status = 'in_progress') AS in_progress,"
        " (SELECT COUNT(*) FROM checklist_inspections WHERE status = 'completed'"
        "   AND completed_on >= ?) AS completed_last_30_days,"
        " (SELECT COUNT(*) FROM checklist_inspections WHERE status = 'completed'"
        "   AND result = 'fail' AND completed_on >= ?) AS failed_last_30_days,"
        " (SELECT COUNT(*) FROM checklist_templates WHERE status = 'active')"
        "   AS active_templates",
        params=lambda as_of: (
            (as_of - timedelta(days=29)).isoformat(),
            (as_of - timedelta(days=29)).isoformat(),
        ),
    ),
    "scaffold_tags": SectionSpec(
        "scaffold_tags",
        "SELECT (SELECT COUNT(*) FROM scaffold_tags WHERE status = 'active')"
        "   AS active_tags,"
        " (SELECT COUNT(*) FROM scaffold_tags WHERE status = 'active'"
        "   AND current_kind = 'red') AS red_tags,"
        " (SELECT COUNT(*) FROM scaffold_tags WHERE status = 'active'"
        "   AND current_kind = 'amber') AS amber_tags,"
        " (SELECT COUNT(*) FROM scaffold_tag_history WHERE assessed_on >= ?)"
        "   AS assessments_last_7_days",
        params=lambda as_of: ((as_of - timedelta(days=6)).isoformat(),),
    ),
    "capacity": SectionSpec(
        "capacity_plans",
        "SELECT (SELECT COUNT(*) FROM capacity_plans WHERE status = 'draft')"
        "   AS draft_plans,"
        " (SELECT COUNT(*) FROM capacity_plans WHERE status = 'applied')"
        "   AS applied_plans,"
        " (SELECT COALESCE(SUM(l.overflow_units), 0) FROM capacity_plan_lines l"
        "   JOIN capacity_plans p ON p.id = l.plan_id WHERE p.status = 'draft')"
        "   AS draft_overflow_units",
    ),
    "disputes": SectionSpec(
        "disputes",
        "SELECT (SELECT COUNT(*) FROM disputes"
        "   WHERE status IN ('open', 'under_review')) AS open_disputes,"
        " (SELECT COALESCE(SUM(amount_cents), 0) FROM disputes"
        "   WHERE status IN ('open', 'under_review')) AS open_amount_cents,"
        " (SELECT COUNT(*) FROM disputes"
        "   WHERE status IN ('open', 'under_review') AND opened_on < ?)"
        "   AS open_over_30_days,"
        " (SELECT COUNT(*) FROM disputes WHERE resolved_on >= ?)"
        "   AS resolved_last_30_days",
        params=lambda as_of: (
            (as_of - timedelta(days=30)).isoformat(),
            (as_of - timedelta(days=29)).isoformat(),
        ),
    ),
    "portal": SectionSpec(
        "portal_packs",
        "SELECT (SELECT COUNT(*) FROM portal_packs WHERE status = 'active')"
        "   AS active_packs,"
        " (SELECT COUNT(*) FROM portal_packs WHERE status = 'active'"
        "   AND next_due_on <= ?) AS packs_due,"
        " (SELECT COUNT(*) FROM portal_pack_generations"
        "   WHERE generated_on >= ?) AS generated_last_30_days",
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of - timedelta(days=29)).isoformat(),
        ),
    ),
    "weather": SectionSpec(
        "weather_records",
        "SELECT (SELECT COUNT(*) FROM weather_records WHERE kind = 'forecast'"
        "   AND status = 'active' AND valid_date BETWEEN ? AND ?)"
        "   AS forecasts_next_7_days,"
        " (SELECT COUNT(*) FROM weather_records WHERE kind = 'observation'"
        "   AND status = 'active' AND valid_date >= ?)"
        "   AS observations_last_30_days,"
        " (SELECT COUNT(*) FROM weather_records WHERE status = 'active'"
        "   AND condition = 'storm' AND valid_date >= ?)"
        "   AS storm_records_last_30_days,"
        " (SELECT COALESCE(MAX(wind_kmh), 0) FROM weather_records"
        "   WHERE kind = 'forecast' AND status = 'active'"
        "   AND valid_date BETWEEN ? AND ?) AS max_forecast_wind_next_7_days",
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of + timedelta(days=6)).isoformat(),
            (as_of - timedelta(days=29)).isoformat(),
            (as_of - timedelta(days=29)).isoformat(),
            as_of.isoformat(),
            (as_of + timedelta(days=6)).isoformat(),
        ),
    ),
    "subcontractor_depth": SectionSpec(
        "subcontractor_rates",
        "SELECT (SELECT COUNT(*) FROM subcontractor_rates WHERE status = 'active')"
        "   AS active_framework_rates,"
        " (SELECT COALESCE(SUM(crews_available), 0) FROM subcontractor_capacity"
        "   WHERE capacity_date BETWEEN ? AND ?) AS crews_stated_next_14_days,"
        " (SELECT COUNT(*) FROM subcontractor_defects WHERE status = 'open')"
        "   AS open_defects,"
        " (SELECT COUNT(*) FROM subcontractor_defects WHERE status = 'open'"
        "   AND severity = 'critical') AS open_critical_defects",
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of + timedelta(days=13)).isoformat(),
        ),
    ),
    "disposal": SectionSpec(
        "disposal_lots",
        "SELECT (SELECT COUNT(*) FROM disposal_lots WHERE status = 'open')"
        "   AS open_lots,"
        " (SELECT COUNT(*) FROM disposal_bids WHERE status = 'active')"
        "   AS active_bids,"
        " (SELECT COALESCE(SUM(proceeds_cents), 0) FROM disposal_lots"
        "   WHERE status = 'awarded') AS awaiting_settlement_cents,"
        " (SELECT COALESCE(SUM(gain_loss_cents), 0) FROM disposal_lots"
        "   WHERE status = 'settled' AND settled_on >= ?)"
        "   AS settled_gain_loss_last_365_days",
        params=lambda as_of: ((as_of - timedelta(days=364)).isoformat(),),
    ),
    "quality_audits": SectionSpec(
        "quality_audits",
        "SELECT (SELECT COUNT(*) FROM quality_audit_findings"
        "   WHERE status IN ('open', 'actioned')) AS open_findings,"
        " (SELECT COUNT(*) FROM quality_audit_findings"
        "   WHERE status IN ('open', 'actioned') AND severity = 'critical')"
        "   AS open_critical_findings,"
        " (SELECT COUNT(*) FROM quality_corrective_actions"
        "   WHERE status IN ('open', 'completed') AND due_on < ?)"
        "   AS overdue_actions,"
        " (SELECT COUNT(*) FROM quality_audits WHERE status = 'closed'"
        "   AND closed_on >= ?) AS audits_closed_last_90_days",
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of - timedelta(days=89)).isoformat(),
        ),
    ),
    "onboarding": SectionSpec(
        "onboarding_cases",
        "SELECT (SELECT COUNT(*) FROM onboarding_cases"
        "   WHERE status IN ('open', 'in_checks')) AS live_cases,"
        " (SELECT COUNT(*) FROM onboarding_cases"
        "   WHERE status = 'approved') AS approved_awaiting_activation,"
        " (SELECT COUNT(*) FROM onboarding_cases"
        "   WHERE status = 'activated' AND activated_on >= ?)"
        "   AS activations_last_90_days,"
        " (SELECT COUNT(*) FROM onboarding_checks"
        "   WHERE outcome = 'fail') AS failed_checks",
        params=lambda as_of: ((as_of - timedelta(days=89)).isoformat(),),
    ),
    "programmes": SectionSpec(
        "programmes",
        "SELECT (SELECT COUNT(*) FROM programmes WHERE status = 'active')"
        "   AS active_programmes,"
        " (SELECT COUNT(*) FROM programme_phases"
        "   WHERE status IN ('planned', 'in_progress')"
        "   AND planned_end_on < ?) AS late_open_phases,"
        " (SELECT COUNT(*) FROM programme_phases WHERE status = 'in_progress')"
        "   AS phases_in_progress,"
        " (SELECT COUNT(*) FROM programme_phase_dependencies) AS dependencies",
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "waivers": SectionSpec(
        "hire_waivers",
        "SELECT (SELECT COUNT(*) FROM hire_waivers WHERE status = 'active')"
        "   AS active_waivers,"
        " (SELECT COALESCE(SUM(premium_cents), 0) FROM hire_waivers)"
        "   AS premium_cents,"
        " (SELECT COUNT(*) FROM waiver_claims) AS claims,"
        " (SELECT COALESCE(SUM(offset_cents), 0) FROM waiver_claims)"
        "   AS offset_cents",
    ),
    "investigations": SectionSpec(
        "incident_investigations",
        "SELECT (SELECT COUNT(*) FROM incident_investigations"
        "   WHERE status IN ('open', 'concluded')) AS live_investigations,"
        " (SELECT COUNT(*) FROM incident_investigations"
        "   WHERE status IN ('open', 'concluded') AND due_on < ?)"
        "   AS overdue_investigations,"
        " (SELECT COUNT(*) FROM incident_investigations"
        "   WHERE status = 'signed_off') AS signed_off,"
        " (SELECT COUNT(*) FROM incident_investigations"
        "   WHERE status IN ('concluded', 'signed_off'))"
        "   AS concluded_or_signed_off,"
        " (SELECT COUNT(*) FROM investigation_recommendations"
        "   WHERE status = 'open') AS open_recommendations,"
        " (SELECT COUNT(*) FROM investigation_evidence) AS evidence_items",
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "load_checks": SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM load_checks) AS checks,"
        " (SELECT COUNT(*) FROM load_checks WHERE overall_pass = 0)"
        "   AS failing_checks,"
        " (SELECT COUNT(*) FROM load_checks WHERE checked_on >= ?)"
        "   AS checks_last_90_days",
        params=lambda as_of: ((as_of - timedelta(days=89)).isoformat(),),
    ),
    "approvals": SectionSpec(
        "approval_chains",
        "SELECT (SELECT COUNT(*) FROM approval_chains WHERE status = 'pending')"
        "   AS pending_chains,"
        " (SELECT COUNT(*) FROM approval_chains WHERE status = 'pending'"
        "   AND expires_on < ?) AS pending_past_expiry,"
        " (SELECT COUNT(*) FROM approval_chains WHERE status = 'approved')"
        "   AS approved_chains,"
        " (SELECT COUNT(*) FROM approval_chains WHERE status = 'approved'"
        "   AND applied_on IS NULL) AS approved_unapplied,"
        " (SELECT COUNT(*) FROM approval_chains WHERE status = 'rejected')"
        "   AS rejected_chains,"
        " (SELECT COUNT(*) FROM approval_delegations"
        "   WHERE revoked_on IS NULL AND starts_on <= ? AND ends_on >= ?)"
        "   AS live_delegations",
        params=lambda as_of: (
            as_of.isoformat(),
            as_of.isoformat(),
            as_of.isoformat(),
        ),
    ),
    "data_quality": SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM data_quality_rules WHERE enabled = 1)"
        "   AS enabled_rules,"
        " (SELECT COUNT(*) FROM data_quality_runs) AS runs,"
        " COALESCE((SELECT violation_count FROM data_quality_runs"
        "   ORDER BY run_on DESC, id DESC LIMIT 1), 0)"
        "   AS latest_run_violations,"
        " COALESCE((SELECT critical_count + error_count"
        "   FROM data_quality_runs ORDER BY run_on DESC, id DESC LIMIT 1), 0)"
        "   AS latest_run_serious_violations",
    ),
    "lifecycle": SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM component_lifecycle_events) AS events,"
        " (SELECT COUNT(DISTINCT component_id) FROM component_lifecycle_events)"
        "   AS lines_with_history,"
        " (SELECT COUNT(*) FROM components WHERE expected_life_years > 0)"
        "   AS lines_with_expected_life,"
        " (SELECT COUNT(*) FROM components c WHERE c.expected_life_years > 0"
        "   AND EXISTS (SELECT 1 FROM component_lifecycle_events e"
        "     WHERE e.component_id = c.id"
        "     AND e.kind IN ('acquired', 'commissioned'))"
        "   AND date((SELECT MIN(e.occurred_on) FROM component_lifecycle_events e"
        "     WHERE e.component_id = c.id"
        "     AND e.kind IN ('acquired', 'commissioned')),"
        "     '+' || c.expected_life_years || ' years') < ?"
        "   AND MAX("
        "     (SELECT COALESCE(SUM(CASE WHEN kind = 'acquired' THEN quantity END), 0)"
        "        FROM component_lifecycle_events e WHERE e.component_id = c.id),"
        "     (SELECT COALESCE(SUM(CASE WHEN kind = 'commissioned' THEN quantity END), 0)"
        "        FROM component_lifecycle_events e WHERE e.component_id = c.id))"
        "   > (SELECT COALESCE(SUM(CASE WHEN kind = 'retired' THEN quantity END), 0)"
        "        FROM component_lifecycle_events e WHERE e.component_id = c.id))"
        "   AS past_expected_life,"
        " (SELECT COALESCE(SUM(quantity), 0) FROM component_lifecycle_events"
        "   WHERE kind = 'retired') AS retired_quantity",
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "competency": SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM competency_requirements) AS requirements,"
        " (SELECT COUNT(*) FROM competency_assessments) AS assessments,"
        " (SELECT COUNT(*) FROM competency_assessments"
        "   WHERE expires_on IS NOT NULL AND expires_on >= ? AND expires_on <= ?)"
        "   AS assessments_expiring_90_days,"
        " (SELECT COUNT(*) FROM training_sessions WHERE status = 'draft')"
        "   AS draft_sessions",
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of + timedelta(days=90)).isoformat(),
        ),
    ),
    "yard_audits": SectionSpec(
        "yard_audits",
        "SELECT (SELECT COUNT(*) FROM yard_audit_items"
        "   WHERE action_status = 'open') AS open_actions,"
        " (SELECT COUNT(*) FROM yard_audit_items"
        "   WHERE action_status = 'open' AND action_due_on < ?)"
        "   AS overdue_actions,"
        " (SELECT COUNT(*) FROM yard_audit_items"
        "   WHERE action_status = 'completed') AS actions_awaiting_verification,"
        " (SELECT COUNT(*) FROM yard_audits WHERE status = 'completed'"
        "   AND completed_on >= ?) AS completed_last_90_days",
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of - timedelta(days=89)).isoformat(),
        ),
    ),
    "roster": SectionSpec(
        "roster_periods",
        "SELECT (SELECT COUNT(*) FROM roster_periods WHERE status = 'published')"
        "   AS published_periods,"
        " (SELECT COUNT(*) FROM roster_periods WHERE status = 'draft')"
        "   AS draft_periods,"
        " (SELECT COUNT(*) FROM roster_assignments WHERE kind = 'work')"
        "   AS work_assignments,"
        " (SELECT COUNT(*) FROM roster_assignments WHERE kind = 'rest')"
        "   AS rest_assignments,"
        " (SELECT COUNT(*) FROM shift_patterns WHERE status = 'active')"
        "   AS active_patterns",
    ),
    "portal_access": SectionSpec(
        "portal_access_grants",
        "SELECT (SELECT COUNT(*) FROM portal_access_grants WHERE status = 'active'"
        "   AND valid_from <= ? AND valid_to >= ?) AS grants_in_window,"
        " (SELECT COUNT(*) FROM portal_access_grants WHERE status = 'active'"
        "   AND valid_to >= ? AND valid_to <= ?) AS grants_expiring_30_days,"
        " (SELECT COUNT(*) FROM portal_access_log) AS log_entries,"
        " (SELECT COUNT(*) FROM portal_access_log WHERE outcome = 'denied') AS denied,"
        " (SELECT COUNT(*) FROM portal_access_log WHERE action = 'generate'"
        "   AND outcome = 'allowed') AS generations",
        params=lambda as_of: (
            as_of.isoformat(),
            as_of.isoformat(),
            as_of.isoformat(),
            (as_of + timedelta(days=30)).isoformat(),
        ),
    ),
    "telematics": SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM vehicle_pings) AS pings,"
        " (SELECT COUNT(DISTINCT vehicle_id) FROM vehicle_pings) AS tracked_vehicles,"
        " (SELECT COUNT(*) FROM vehicles v WHERE v.status = 'active' AND NOT EXISTS"
        "   (SELECT 1 FROM vehicle_pings p WHERE p.vehicle_id = v.id"
        "    AND substr(p.recorded_at, 1, 10) >= ?)) AS stale_vehicles_7_days,"
        " (SELECT COUNT(*) FROM vehicle_pings WHERE source = 'csv') AS csv_pings",
        params=lambda as_of: ((as_of - timedelta(days=7)).isoformat(),),
    ),
    "design_library": SectionSpec(
        "design_templates",
        "SELECT (SELECT COUNT(*) FROM design_template_uses) AS uses,"
        " (SELECT COUNT(*) FROM design_templates t WHERE NOT EXISTS"
        "   (SELECT 1 FROM design_template_uses u WHERE u.template_id = t.id))"
        "   AS never_used_templates",
    ),
    "extensions": SectionSpec(
        "hire_extension_requests",
        "SELECT (SELECT COUNT(*) FROM hire_extension_requests"
        "   WHERE status = 'pending' AND expires_on IS NOT NULL AND expires_on < ?)"
        "   AS expired_pending,"
        " (SELECT COALESCE(SUM(extension_charge_cents), 0)"
        "   FROM hire_extension_requests WHERE status = 'pending')"
        "   AS pending_charge_cents,"
        " (SELECT COALESCE(SUM(extension_charge_cents), 0)"
        "   FROM hire_extension_requests WHERE status = 'applied')"
        "   AS applied_charge_cents,"
        " (SELECT COALESCE(SUM(extra_weeks), 0) FROM hire_extension_requests"
        "   WHERE status = 'applied') AS applied_extra_weeks",
        params=lambda as_of: (as_of.isoformat(),),
    ),
}

testing_section = build_section(_SPECS["testing"])
fleet_section = build_section(_SPECS["fleet"])
requests_section = build_section(_SPECS["requests"])
training_section = build_section(_SPECS["training"])
simulation_section = build_section(_SPECS["simulation"])
optimisation_section = build_section(_SPECS["optimisation"])
checklists_section = build_section(_SPECS["checklists"])
portal_section = build_section(_SPECS["portal"])
scaffold_tags_section = build_section(_SPECS["scaffold_tags"])
capacity_section = build_section(_SPECS["capacity"])
disputes_section = build_section(_SPECS["disputes"])
weather_section = build_section(_SPECS["weather"])
subcontractor_depth_section = build_section(_SPECS["subcontractor_depth"])
disposal_section = build_section(_SPECS["disposal"])
quality_audits_section = build_section(_SPECS["quality_audits"])
onboarding_section = build_section(_SPECS["onboarding"])
programmes_section = build_section(_SPECS["programmes"])
waivers_section = build_section(_SPECS["waivers"])
load_checks_section = build_section(_SPECS["load_checks"])
investigations_section = build_section(_SPECS["investigations"])

approvals_section = build_section(_SPECS["approvals"])
data_quality_section = build_section(_SPECS["data_quality"])
roster_section = build_section(_SPECS["roster"])
lifecycle_section = build_section(_SPECS["lifecycle"])
competency_section = build_section(_SPECS["competency"])
yard_audits_section = build_section(_SPECS["yard_audits"])
portal_access_section = build_section(_SPECS["portal_access"])
telematics_section = build_section(_SPECS["telematics"])
design_library_section = build_section(_SPECS["design_library"])
extensions_section = build_section(_SPECS["extensions"])
