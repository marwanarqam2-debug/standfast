"""Doctor checks for testing, fleet and service-request integrity.

Split from :mod:`standfast.doctor` so neither module grows past
the size cap; the spec shape is doctor's ``CheckSpec`` tuple of
(name, counting SQL, ok detail, problem detail with ``{n}``).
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
)
