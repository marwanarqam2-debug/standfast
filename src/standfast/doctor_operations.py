"""Doctor checks for testing, fleet, requests, simulation, audit,
optimisation, checklists and portal packs.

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
        "      AND b.action = 'payroll.pay_run_approve'))"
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
        "portal_generation_manifests",
        "SELECT COUNT(*) AS n FROM portal_pack_generations"
        " WHERE length(manifest_sha256) != 64"
        " OR json_valid(section_counts) = 0 OR period_from > period_to",
        "every portal generation carries a manifest hash and a sane period",
        "{n} portal generation(s) with a broken manifest or period",
    ),
)
