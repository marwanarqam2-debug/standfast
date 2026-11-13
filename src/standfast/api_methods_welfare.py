"""API methods for welfare, near misses, design checks, slotting."""

from __future__ import annotations

from standfast import design_checks, slotting, welfare, welfare_near_miss, welfare_reports
from standfast.api_params import MethodTable, bind_service

m = bind_service

WELFARE_METHODS: MethodTable = {
    "welfare.check": m(welfare.run_welfare_check, "snapshot a fatigue window, derive the band"),
    "welfare.list": m(welfare.list_welfare_checks, "welfare checks by status, band or member"),
    "welfare.get": m(welfare.get_welfare_check, "one check with its actions"),
    "welfare.complete": m(welfare.complete_welfare_check, "segregated completion, actions settled"),
    "welfare.cancel": m(welfare.cancel_welfare_check, "cancel an open check with a reason"),
    "welfare.action_add": m(welfare.add_welfare_action, "raise an action on an open check"),
    "welfare.action_done": m(
        welfare.complete_welfare_action, "action done with evidence, segregated"
    ),
    "welfare.action_cancel": m(
        welfare.cancel_welfare_action, "cancel an open action with a reason"
    ),
    "welfare.summary": m(
        welfare_reports.welfare_summary, "open bands, overdue actions, unchecked crew"
    ),
    "near_miss.log": m(welfare_near_miss.log_near_miss, "log a near miss for segregated review"),
    "near_miss.list": m(
        welfare_near_miss.list_near_misses, "near misses by status, severity or category"
    ),
    "near_miss.get": m(welfare_near_miss.get_near_miss, "one near miss"),
    "near_miss.review": m(
        welfare_near_miss.review_near_miss, "segregated review or close with notes"
    ),
    "design_check.open": m(
        design_checks.open_design_check, "open a check, checker not the designer"
    ),
    "design_check.list": m(
        design_checks.list_design_checks, "design checks by status, design or checker"
    ),
    "design_check.get": m(design_checks.get_design_check, "one check with findings"),
    "design_check.finding_add": m(
        design_checks.add_design_finding, "raise a finding, checker only"
    ),
    "design_check.finding_resolve": m(
        design_checks.resolve_design_finding, "resolve a finding or accept a non-critical one"
    ),
    "design_check.decide": m(
        design_checks.decide_design_check, "sign off or reject, verdict derived"
    ),
    "design_check.cancel": m(
        design_checks.cancel_design_check, "cancel an open check with a reason"
    ),
    "design_check.summary": m(
        design_checks.design_check_summary, "critical findings, stale, unchecked"
    ),
    "slotting.plan": m(slotting.create_slotting_plan, "suggest transfers covering pick shortfalls"),
    "slotting.list": m(slotting.list_slotting_plans, "slotting plans by status or yard"),
    "slotting.get": m(slotting.get_slotting_plan, "one plan with lines"),
    "slotting.apply": m(slotting.apply_slotting_plan, "apply as draft transfers, segregated"),
    "slotting.archive": m(slotting.archive_slotting_plan, "archive a draft plan"),
    "slotting.frequency": m(
        slotting.pick_frequency, "exact pick events and quantity per component"
    ),
    "slotting.summary": m(slotting.slotting_summary, "plans by status and draft volume"),
}
