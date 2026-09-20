"""Doctor checks for welfare, design checks and slotting coherence."""

from __future__ import annotations

# (name, counting SQL returning one row with column n, ok, problem)
WELFARE_SPECS: tuple[tuple[str, str, str, str], ...] = (
    (
        "welfare_segregation_coherent",
        "SELECT COUNT(*) AS n FROM welfare_checks WHERE "
        "(status = 'completed' AND (completed_by IS NULL "
        "OR lower(completed_by) = lower(checked_by))) "
        "OR overtime_minutes > worked_minutes "
        "OR EXISTS (SELECT 1 FROM welfare_actions a "
        "WHERE a.welfare_check_id = welfare_checks.id "
        "AND welfare_checks.status = 'completed' AND a.status = 'open')",
        "completed welfare checks are segregated, overtime within worked, "
        "no open actions left behind",
        "{n} welfare check(s) breaking segregation, overtime or open-action rules",
    ),
    (
        "design_check_independence_coherent",
        "SELECT COUNT(*) AS n FROM design_checks WHERE "
        "lower(checker) = lower(designer) "
        "OR (status = 'signed_off' AND (verdict IS NULL OR verdict = 'fail')) "
        "OR (status = 'rejected' AND verdict != 'fail') "
        "OR EXISTS (SELECT 1 FROM design_check_findings f "
        "WHERE f.design_check_id = design_checks.id "
        "AND f.severity = 'critical' AND f.status = 'accepted')",
        "design checks are independent, verdicts match status, critical findings never accepted",
        "{n} design check(s) breaking independence or verdict coherence",
    ),
    (
        "slotting_applied_coherent",
        "SELECT COUNT(*) AS n FROM slotting_plans WHERE "
        "(status = 'applied' AND (applied_by IS NULL "
        "OR lower(applied_by) = lower(created_by) "
        "OR NOT EXISTS (SELECT 1 FROM slotting_plan_lines l "
        "WHERE l.slotting_plan_id = slotting_plans.id "
        "AND l.transfer_order_id IS NOT NULL))) "
        "OR EXISTS (SELECT 1 FROM slotting_plan_lines l "
        "JOIN yard_locations fl ON fl.id = l.from_location_id "
        "JOIN yard_locations tl ON tl.id = l.to_location_id "
        "WHERE l.slotting_plan_id = slotting_plans.id "
        "AND (tl.yard_id != slotting_plans.yard_id OR fl.yard_id = tl.yard_id))",
        "applied slotting plans are segregated, linked to transfers, "
        "and move stock between yards into the demand yard",
        "{n} slotting plan(s) breaking apply segregation, linkage or yard rules",
    ),
)
