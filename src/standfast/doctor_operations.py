"""Doctor checks for testing, fleet, requests, simulation, audit,
optimisation, checklists, portal packs, tags, capacity, disputes,
weather, subcontractor depth, disposal, quality audits,
onboarding, programmes, waivers, load checks, investigations,
approvals, data quality, rostering, component lifecycle and
contract links.

Kept apart from :mod:`standfast.doctor` for the size cap; specs
use doctor's ``CheckSpec`` shape: name, counting SQL, ok detail,
problem detail with ``{n}``.
"""

from __future__ import annotations

CheckSpec = tuple[str, str, str, str]

OPERATIONS_SPECS: tuple[CheckSpec, ...] = (
    (
        "component_test_quantities",
        "SELECT COUNT(*) AS n FROM component_tests"
        " WHERE quantity_passed + quantity_failed != quantity_tested"
        " OR quantity_tested <= 0 OR quantity_failed < 0",
        "every batch test's passed + failed equals tested",
        "{n} batch test(s) whose quantities do not add up",
    ),
    (
        "component_test_regime_consistency",
        "SELECT COUNT(*) AS n FROM component_tests t"
        " JOIN test_regimes r ON r.id = t.regime_id"
        " JOIN components c ON c.id = t.component_id"
        " WHERE t.kind != r.kind OR t.method != r.method"
        " OR (r.component_id IS NOT NULL AND r.component_id != t.component_id)"
        " OR (r.category IS NOT NULL AND r.category != c.category)",
        "every regime test matches its regime's kind, method and target",
        "{n} batch test(s) inconsistent with their test regime",
    ),
    (
        "vehicle_inspection_results",
        "SELECT COUNT(*) AS n FROM vehicle_inspections i WHERE"
        " (i.result = 'fail' AND NOT EXISTS (SELECT 1 FROM vehicle_defects d"
        "   WHERE d.inspection_id = i.id AND d.severity IN ('major', 'critical')))"
        " OR (i.result = 'pass' AND EXISTS (SELECT 1 FROM vehicle_defects d"
        "   WHERE d.inspection_id = i.id AND d.severity IN ('major', 'critical')))",
        "every inspection result matches its defect severities",
        "{n} vehicle inspection(s) whose result contradicts their defects",
    ),
    (
        "vehicle_defect_consistency",
        "SELECT COUNT(*) AS n FROM vehicle_defects d"
        " JOIN vehicle_inspections i ON i.id = d.inspection_id"
        " LEFT JOIN maintenance_schedules m ON m.id = d.maintenance_schedule_id"
        " WHERE d.vehicle_id != i.vehicle_id"
        " OR (m.id IS NOT NULL AND (m.vehicle_id IS NULL"
        "     OR m.vehicle_id != d.vehicle_id))",
        "every defect belongs to its inspection's vehicle and schedule",
        "{n} vehicle defect(s) pointing at the wrong vehicle or schedule",
    ),
    (
        "driver_licence_holders",
        "SELECT COUNT(*) AS n FROM driver_licences l"
        " JOIN crew_members m ON m.id = l.member_id"
        " WHERE l.status = 'active' AND (m.role != 'driver' OR m.active = 0)",
        "every active licence belongs to an active driver",
        "{n} active licence(s) held by non-drivers or inactive members",
    ),
    (
        "service_request_sla_dates",
        "SELECT COUNT(*) AS n FROM service_requests"
        " WHERE sla_due_on != date(requested_on, '+' || sla_days || ' days')",
        "every request SLA due date is requested date plus its SLA days",
        "{n} service request(s) whose SLA due date does not reconcile",
    ),
    (
        "service_request_conversions",
        "SELECT COUNT(*) AS n FROM service_requests WHERE"
        " (status = 'scheduled' AND scheduled_job_id IS NULL)"
        " OR (scheduled_job_id IS NOT NULL AND converted_hire_id IS NOT NULL)"
        " OR (kind = 'extend' AND status = 'completed'"
        "     AND converted_hire_id IS NOT NULL AND converted_hire_id != hire_id)",
        "every converted request links exactly one outcome",
        "{n} service request(s) with incoherent conversion links",
    ),
    (
        "simulation_run_results",
        "SELECT COUNT(*) AS n FROM simulation_runs"
        " WHERE json_valid(result_json) = 0"
        " OR json_extract(result_json, '$.label') != 'projection'"
        " OR json_extract(result_json, '$.assumptions') IS NULL",
        "every stored simulation run is a labelled projection with assumptions",
        "{n} simulation run(s) missing the projection label or assumptions",
    ),
    (
        "simulation_purchase_components",
        "SELECT COUNT(*) AS n FROM simulation_purchases p"
        " JOIN components c ON c.id = p.component_id"
        " WHERE c.status != 'active'",
        "every scenario purchase targets an active component",
        "{n} scenario purchase(s) targeting a retired component",
    ),
    (
        "audit_segregation_enforced",
        "SELECT COUNT(*) AS n FROM ("
        " SELECT a.entity_type, a.entity_id, a.actor FROM audit_log a"
        " JOIN audit_log b ON b.entity_type = a.entity_type"
        "  AND b.entity_id = a.entity_id AND b.actor = a.actor"
        " WHERE a.entity_id IS NOT NULL AND ("
        "  (a.action = 'stocktake.submit' AND b.action = 'stocktake.approve')"
        "  OR (a.action = 'risk_assessment.create'"
        "      AND b.action = 'risk_assessment.approve')"
        "  OR (a.action = 'sub_invoice.receive' AND b.action = 'sub_invoice.approve')"
        "  OR (a.action = 'payroll.pay_run_create'"
        "      AND b.action = 'payroll.pay_run_approve')"
        "  OR (a.action = 'dispute.open'"
        "      AND b.action IN ('dispute.resolved_credit',"
        "                       'dispute.resolved_writeoff', 'dispute.rejected'))"
        "  OR (a.action = 'disposal.create' AND b.action = 'disposal.award'))"
        " GROUP BY a.entity_type, a.entity_id, a.actor)",
        "no enforced segregation pair was performed by one actor",
        "{n} record(s) where one actor did both sides of a segregated pair",
    ),
    (
        "optimisation_line_arithmetic",
        "SELECT COUNT(*) AS n FROM optimisation_lines"
        " WHERE recommended_fleet != cycle_stock + safety_stock"
        " OR capital_cents != reorder_quantity * unit_cost_cents"
        " OR position != available + on_order",
        "every optimisation line's fleet, capital and position reconcile",
        "{n} optimisation line(s) whose arithmetic does not reconcile",
    ),
    (
        "checklist_completion_links",
        "SELECT COUNT(*) AS n FROM checklist_inspections ci"
        " WHERE ci.status = 'completed' AND (ci.inspection_id IS NULL"
        "  OR EXISTS (SELECT 1 FROM checklist_items i"
        "   WHERE i.template_id = ci.template_id AND NOT EXISTS"
        "   (SELECT 1 FROM checklist_results r"
        "    WHERE r.checklist_inspection_id = ci.id AND r.item_id = i.id)))",
        "every completed checklist links an inspection and answered every item",
        "{n} completed checklist(s) missing an inspection or an answer",
    ),
    (
        "scaffold_tag_history_current",
        "SELECT COUNT(*) AS n FROM scaffold_tags t"
        " WHERE NOT EXISTS (SELECT 1 FROM scaffold_tag_history h"
        "  WHERE h.tag_id = t.id)"
        " OR t.current_kind != (SELECT h.kind FROM scaffold_tag_history h"
        "  WHERE h.tag_id = t.id ORDER BY h.assessed_on DESC, h.id DESC LIMIT 1)",
        "every tag's colour matches its latest assessment",
        "{n} scaffold tag(s) whose colour disagrees with their history",
    ),
    (
        "capacity_line_arithmetic",
        "SELECT COUNT(*) AS n FROM capacity_plan_lines l"
        " JOIN capacity_plans p ON p.id = l.plan_id"
        " WHERE l.overflow_units != CASE WHEN l.capacity_units = 0 THEN 0"
        "   ELSE MAX(0, l.projected_units - l.capacity_units) END"
        " OR (l.capacity_units = 0 AND l.utilisation_bp IS NOT NULL)"
        " OR (l.capacity_units > 0 AND l.utilisation_bp"
        "     != l.projected_units * 10000 / l.capacity_units)"
        " OR l.projected_units < (l.current_units * (10000 + p.growth_bp)"
        "     + 9999) / 10000"
        " OR l.projected_units > (l.current_units * (10000 + p.growth_bp)"
        "     + 9999) / 10000",
        "every capacity line's projection, overflow and utilisation reconcile",
        "{n} capacity line(s) whose arithmetic does not reconcile",
    ),
    (
        "dispute_resolution_coherence",
        "SELECT COUNT(*) AS n FROM disputes d"
        " WHERE (d.status IN ('resolved_credit', 'resolved_writeoff', 'rejected')"
        "        AND d.resolved_by = d.opened_by)"
        " OR (d.status = 'withdrawn' AND d.resolved_by != d.opened_by)"
        " OR (d.credit_note_id IS NOT NULL AND NOT EXISTS"
        "     (SELECT 1 FROM credit_notes cn WHERE cn.id = d.credit_note_id"
        "      AND cn.invoice_id = d.invoice_id"
        "      AND cn.amount_cents = d.amount_cents))",
        "every dispute resolution is segregated and credits reconcile",
        "{n} dispute(s) with incoherent resolution or credit",
    ),
    (
        "portal_generation_manifests",
        "SELECT COUNT(*) AS n FROM portal_pack_generations"
        " WHERE length(manifest_sha256) != 64"
        " OR json_valid(section_counts) = 0 OR period_from > period_to",
        "every portal generation carries a manifest hash and a sane period",
        "{n} portal generation(s) with a broken manifest or period",
    ),
    (
        "weather_active_unique",
        "SELECT COUNT(*) AS n FROM (SELECT kind, valid_date, site_id"
        " FROM weather_records WHERE status = 'active'"
        " GROUP BY kind, valid_date, site_id HAVING COUNT(*) > 1)",
        "at most one active weather record per kind, date and site",
        "{n} weather slot(s) with more than one active record",
    ),
    (
        "subcontractor_rate_windows",
        "SELECT COUNT(*) AS n FROM subcontractor_rates a"
        " JOIN subcontractor_rates b ON b.id > a.id"
        "  AND b.subcontractor_id = a.subcontractor_id"
        "  AND b.rate_kind = a.rate_kind AND b.description = a.description"
        "  AND a.status = 'active' AND b.status = 'active'"
        "  AND a.valid_from <= COALESCE(b.valid_to, '9999-12-31')"
        "  AND b.valid_from <= COALESCE(a.valid_to, '9999-12-31')",
        "no two active framework rates overlap for the same rate",
        "{n} overlapping framework rate pair(s)",
    ),
    (
        "disposal_award_coherence",
        "SELECT COUNT(*) AS n FROM disposal_lots l"
        " WHERE (l.status IN ('awarded', 'settled') AND ("
        "   l.gain_loss_cents != l.proceeds_cents - l.book_value_cents"
        "   OR l.awarded_by = l.created_by"
        "   OR l.book_value_cents != l.cost_cents - l.accumulated_cents"
        "   OR COALESCE((SELECT SUM(i.allocated_proceeds_cents)"
        "        FROM disposal_lot_items i WHERE i.lot_id = l.id), 0)"
        "      != l.proceeds_cents))",
        "every awarded lot's gain, segregation and allocations reconcile",
        "{n} awarded disposal lot(s) whose figures do not reconcile",
    ),
    (
        "quality_audit_closure_coherence",
        "SELECT COUNT(*) AS n FROM quality_audits a"
        " WHERE (a.status = 'closed' AND (a.closed_by = a.completed_by"
        "        OR EXISTS (SELECT 1 FROM quality_audit_findings f"
        "                   WHERE f.audit_id = a.id"
        "                   AND f.status IN ('open', 'actioned'))))"
        " OR (a.scope_kind = 'yard' AND a.yard_id IS NULL)"
        " OR (a.scope_kind = 'process' AND a.process_name IS NULL)",
        "every closed audit is segregated with no open findings",
        "{n} quality audit(s) with incoherent closure or scope",
    ),
    (
        "corrective_action_coherence",
        "SELECT COUNT(*) AS n FROM quality_corrective_actions ca"
        " JOIN quality_audit_findings f ON f.id = ca.finding_id"
        " WHERE (ca.status = 'verified' AND ca.verified_by = ca.completed_by)"
        " OR (f.status IN ('closed', 'accepted')"
        "     AND ca.status IN ('open', 'completed'))"
        " OR (f.severity = 'critical' AND f.status = 'accepted')",
        "every verified action is segregated and settled findings are whole",
        "{n} corrective action(s) incoherent with their finding",
    ),
    (
        "onboarding_approval_coherence",
        "SELECT COUNT(*) AS n FROM onboarding_cases o"
        " WHERE (o.status IN ('approved', 'activated')"
        "        AND o.approved_by = o.opened_by)"
        " OR (o.status = 'rejected' AND o.rejected_by = o.opened_by)"
        " OR (o.status IN ('approved', 'activated') AND EXISTS ("
        "     SELECT 1 FROM (SELECT 'credit_check' AS k"
        "                    UNION SELECT 'insurance_certificate'"
        "                    UNION SELECT 'site_survey') kinds"
        "     WHERE COALESCE((SELECT c.outcome FROM onboarding_checks c"
        "                     WHERE c.case_id = o.id AND c.check_kind = kinds.k"
        "                     ORDER BY c.id DESC LIMIT 1), 'missing')"
        "           NOT IN ('pass', 'waived')))",
        "every approved case is segregated with all checks passing",
        "{n} onboarding case(s) approved incoherently",
    ),
    (
        "onboarding_activation_coherence",
        "SELECT COUNT(*) AS n FROM onboarding_cases o"
        " WHERE (o.status = 'activated' AND o.customer_id IS NULL)"
        " OR (o.site_id IS NOT NULL AND NOT EXISTS ("
        "     SELECT 1 FROM sites s WHERE s.id = o.site_id"
        "     AND s.customer_id = o.customer_id))",
        "every activated case created its customer and site coherently",
        "{n} onboarding case(s) with incoherent activation",
    ),
    (
        "disposal_live_items_unique",
        "SELECT COUNT(*) AS n FROM (SELECT i.asset_id"
        " FROM disposal_lot_items i JOIN disposal_lots l ON l.id = i.lot_id"
        " WHERE i.asset_id IS NOT NULL AND l.status IN ('draft', 'open')"
        " GROUP BY i.asset_id HAVING COUNT(*) > 1)",
        "no asset sits in two live disposal lots",
        "{n} asset(s) lotted in more than one live lot",
    ),
    (
        "programme_phase_coherence",
        "SELECT COUNT(*) AS n FROM programme_phases ph"
        " JOIN programmes p ON p.id = ph.programme_id"
        " LEFT JOIN hires h ON h.id = ph.hire_id"
        " WHERE ph.planned_end_on !="
        "       date(ph.planned_start_on, '+' || (ph.duration_days - 1) || ' days')"
        " OR (p.status = 'completed'"
        "     AND ph.status IN ('planned', 'in_progress'))"
        " OR (h.id IS NOT NULL AND h.customer_id != p.customer_id)",
        "every phase plan reconciles and links match the customer",
        "{n} programme phase(s) incoherent with plan, programme or hire",
    ),
    (
        "programme_dependency_coherence",
        "SELECT COUNT(*) AS n FROM programme_phase_dependencies d"
        " JOIN programme_phases a ON a.id = d.phase_id"
        " JOIN programme_phases b ON b.id = d.depends_on_phase_id"
        " WHERE a.programme_id != b.programme_id OR d.lag_days < 0",
        "every dependency stays inside one programme",
        "{n} programme dependenc(ies) crossing programmes",
    ),
    (
        "waiver_coherence",
        "SELECT COUNT(*) AS n FROM hire_waivers w"
        " WHERE w.premium_cents !="
        "       (w.hire_value_cents * w.rate_bp + 5000) / 10000"
        " OR (w.status = 'cancelled' AND EXISTS ("
        "     SELECT 1 FROM waiver_claims c WHERE c.hire_waiver_id = w.id))"
        " OR (w.aggregate_cap_cents IS NOT NULL AND ("
        "     SELECT COALESCE(SUM(c.offset_cents), 0) FROM waiver_claims c"
        "     WHERE c.hire_waiver_id = w.id) > w.aggregate_cap_cents)",
        "every waiver premium recomputes and offsets respect caps",
        "{n} waiver(s) with incoherent premium, claims or aggregate offset",
    ),
    (
        "load_check_coherence",
        "SELECT COUNT(*) AS n FROM load_checks"
        " WHERE overall_pass != (bearing_pass AND tie_pass)"
        " OR tie_pass != (tie_count >= required_ties)"
        " OR (bearing_pass = 1 AND utilisation_bp > 10000)",
        "every load check verdict matches its figures",
        "{n} load check(s) whose verdict contradicts their figures",
    ),
    (
        "investigation_lifecycle_coherence",
        "SELECT COUNT(*) AS n FROM incident_investigations v"
        " JOIN incidents i ON i.id = v.incident_id"
        " WHERE v.opened_on < i.occurred_on"
        " OR (v.status IN ('concluded', 'signed_off') AND NOT EXISTS ("
        "     SELECT 1 FROM investigation_evidence e"
        "     WHERE e.investigation_id = v.id))"
        " OR (v.status = 'signed_off' AND EXISTS ("
        "     SELECT 1 FROM investigation_recommendations r"
        "     WHERE r.investigation_id = v.id AND r.status = 'open'))",
        "every concluded investigation has evidence and no undecided recommendations at sign-off",
        "{n} investigation(s) incoherent with incident, evidence or sign-off",
    ),
    (
        "investigation_recommendation_links",
        "SELECT COUNT(*) AS n FROM investigation_recommendations r"
        " JOIN incident_investigations v ON v.id = r.investigation_id"
        " LEFT JOIN corrective_actions a ON a.id = r.corrective_action_id"
        " WHERE (r.status = 'actioned' AND (a.id IS NULL"
        "        OR a.incident_id != v.incident_id))"
        " OR (r.status != 'actioned' AND r.corrective_action_id IS NOT NULL)",
        "every actioned recommendation links an action on its incident",
        "{n} recommendation(s) with incoherent corrective-action links",
    ),
    (
        "investigation_one_live_per_incident",
        "SELECT COUNT(*) AS n FROM (SELECT incident_id"
        " FROM incident_investigations"
        " WHERE status IN ('open', 'concluded')"
        " GROUP BY incident_id HAVING COUNT(*) > 1)",
        "no incident has two live investigations",
        "{n} incident(s) with more than one live investigation",
    ),
    (
        "approval_chain_coherence",
        "SELECT COUNT(*) AS n FROM approval_chains c WHERE"
        " (c.status = 'approved' AND EXISTS (SELECT 1 FROM approval_steps s"
        "   WHERE s.chain_id = c.id AND s.status != 'approved'))"
        " OR (c.status = 'rejected' AND NOT EXISTS (SELECT 1 FROM approval_steps s"
        "   WHERE s.chain_id = c.id AND s.status = 'rejected'))"
        " OR (c.status = 'pending' AND NOT EXISTS (SELECT 1 FROM approval_steps s"
        "   WHERE s.chain_id = c.id AND s.status = 'pending'))"
        " OR EXISTS (SELECT 1 FROM approval_steps s WHERE s.chain_id = c.id"
        "   AND s.decided_by = c.requested_by)",
        "every approval chain status matches its steps and segregation",
        "{n} approval chain(s) incoherent with their steps or requester",
    ),
    (
        "approval_delegation_overlap",
        "SELECT COUNT(*) AS n FROM approval_delegations a"
        " JOIN approval_delegations b ON b.delegator = a.delegator AND b.id > a.id"
        " WHERE a.revoked_on IS NULL AND b.revoked_on IS NULL"
        " AND a.starts_on <= b.ends_on AND b.starts_on <= a.ends_on"
        " AND (a.subject_kind IS NULL OR b.subject_kind IS NULL"
        "      OR a.subject_kind = b.subject_kind)",
        "no delegator has overlapping live delegations",
        "{n} overlapping live approval delegation pair(s)",
    ),
    (
        "data_quality_run_counts",
        "SELECT COUNT(*) AS n FROM data_quality_runs r WHERE"
        " r.violation_count != (SELECT COUNT(*) FROM data_quality_violations v"
        "   WHERE v.run_id = r.id)"
        " OR r.critical_count != (SELECT COUNT(*) FROM data_quality_violations v"
        "   WHERE v.run_id = r.id AND v.severity = 'critical')"
        " OR r.error_count != (SELECT COUNT(*) FROM data_quality_violations v"
        "   WHERE v.run_id = r.id AND v.severity = 'error')",
        "every data-quality run count matches its stored violations",
        "{n} data-quality run(s) whose counts disagree with violations",
    ),
    (
        "roster_coherence",
        "SELECT COUNT(*) AS n FROM roster_assignments a"
        " JOIN roster_periods p ON p.id = a.period_id"
        " WHERE a.work_date < p.starts_on OR a.work_date > p.ends_on"
        " OR (a.kind = 'work') != (a.pattern_id IS NOT NULL)",
        "every roster assignment falls inside its period",
        "{n} roster assignment(s) outside their period or kind-incoherent",
    ),
    (
        "lifecycle_coherence",
        "SELECT COUNT(*) AS n FROM components c WHERE"
        " (SELECT COALESCE(SUM(CASE WHEN kind = 'retired' THEN quantity END), 0)"
        "    FROM component_lifecycle_events e WHERE e.component_id = c.id)"
        "  > MAX("
        "    (SELECT COALESCE(SUM(CASE WHEN kind = 'acquired' THEN quantity END), 0)"
        "       FROM component_lifecycle_events e WHERE e.component_id = c.id),"
        "    (SELECT COALESCE(SUM(CASE WHEN kind = 'commissioned' THEN quantity END), 0)"
        "       FROM component_lifecycle_events e WHERE e.component_id = c.id))"
        " OR EXISTS (SELECT 1 FROM component_lifecycle_events a"
        "   JOIN component_lifecycle_events b"
        "     ON b.component_id = a.component_id AND b.id > a.id"
        "   WHERE a.component_id = c.id AND b.occurred_on < a.occurred_on)",
        "every lifecycle record is coherent and chronological",
        "{n} component line(s) with incoherent lifecycle history",
    ),
    (
        "contract_link_coherence",
        "SELECT (SELECT COUNT(*) FROM hires h"
        "   JOIN contracts c ON c.id = h.contract_id"
        "   WHERE h.customer_id != c.customer_id)"
        " + (SELECT COUNT(*) FROM quotes q"
        "   JOIN contracts c ON c.id = q.contract_id"
        "   WHERE q.customer_id != c.customer_id)"
        " + (SELECT COUNT(*) FROM invoices i"
        "   JOIN contracts c ON c.id = i.contract_id"
        "   WHERE i.customer_id != c.customer_id) AS n",
        "every contract-linked hire, quote and invoice belongs to the contract customer",
        "{n} contract-linked record(s) belonging to another customer",
    ),
    (
        "competency_coherence",
        "SELECT (SELECT COUNT(*) FROM competency_requirements r"
        "   JOIN training_courses c ON c.id = r.course_id WHERE c.status != 'active')"
        " + (SELECT COUNT(*) FROM competency_assessments a"
        "   JOIN crew_members m ON m.id = a.member_id WHERE m.active = 0"
        "   AND a.assessed_on > date('now')) AS n",
        "requirements name active courses; no future assessments for inactive members",
        "{n} competency record(s) incoherent with course or member state",
    ),
    (
        "yard_audit_coherence",
        "SELECT (SELECT COUNT(*) FROM yard_audits a WHERE a.status = 'completed'"
        "   AND EXISTS (SELECT 1 FROM yard_audit_items i"
        "     WHERE i.audit_id = a.id AND i.outcome = 'pending'))"
        " + (SELECT COUNT(*) FROM yard_audit_items i"
        "   JOIN yard_audits a ON a.id = i.audit_id"
        "   WHERE i.action_verified_by IS NOT NULL"
        "   AND i.action_verified_by = a.auditor) AS n",
        "completed yard audits are fully answered; verification is segregated",
        "{n} yard audit record(s) incoherent with completion or segregation",
    ),
    (
        "portal_grant_coherence",
        "SELECT (SELECT COUNT(*) FROM portal_access_log l"
        "   JOIN portal_access_grants g ON g.id = l.grant_id"
        "   JOIN portal_packs p ON p.id = l.pack_id"
        "   WHERE p.customer_id != g.customer_id)"
        " + (SELECT COUNT(*) FROM portal_access_grants"
        "   WHERE valid_from > valid_to) AS n",
        "grant-bound generations belong to the grant customer; windows are sane",
        "{n} portal grant record(s) incoherent with pack customer or window",
    ),
    (
        "telematics_coherence",
        "SELECT COUNT(*) AS n FROM vehicle_pings p"
        " WHERE EXISTS (SELECT 1 FROM vehicle_pings q"
        "   WHERE q.vehicle_id = p.vehicle_id AND q.recorded_at > p.recorded_at"
        "   AND q.odometer_km < p.odometer_km)",
        "ping odometers never run backwards in time",
        "{n} ping(s) followed by a lower odometer reading",
    ),
    (
        "design_template_coherence",
        "SELECT (SELECT COUNT(*) FROM design_templates t"
        "   JOIN designs d ON d.id = t.source_design_id WHERE d.status != 'final')"
        " + (SELECT COUNT(*) FROM design_template_uses u"
        "   JOIN design_templates t ON t.id = u.template_id"
        "   JOIN designs d ON d.id = u.design_id WHERE d.kind != t.kind) AS n",
        "templates come from finalised designs; uses keep the template kind",
        "{n} design template record(s) incoherent with source or use",
    ),
    (
        "extension_request_coherence",
        "SELECT COUNT(*) AS n FROM hire_extension_requests r"
        " JOIN hires h ON h.id = r.hire_id WHERE"
        " r.extension_charge_cents != r.extra_weeks * r.weekly_total_cents"
        " OR (r.status IN ('pending', 'approved')"
        "     AND h.status NOT IN ('draft', 'reserved', 'on_hire'))"
        " OR (r.status = 'approved'"
        "     AND h.expected_end_date != r.current_expected_end)",
        "extension charges reconcile; live requests sit on extendable hires",
        "{n} extension request(s) incoherent with charge, hire state or approved end",
    ),
)
