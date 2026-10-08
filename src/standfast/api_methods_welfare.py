"""API methods for welfare, near misses, design checks, slotting."""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.design_checks import (
    add_design_finding,
    cancel_design_check,
    decide_design_check,
    design_check_summary,
    get_design_check,
    list_design_checks,
    open_design_check,
    resolve_design_finding,
)
from standfast.slotting import (
    apply_slotting_plan,
    archive_slotting_plan,
    create_slotting_plan,
    get_slotting_plan,
    list_slotting_plans,
    pick_frequency,
    slotting_summary,
)
from standfast.welfare import (
    add_welfare_action,
    cancel_welfare_action,
    cancel_welfare_check,
    complete_welfare_action,
    complete_welfare_check,
    get_welfare_check,
    list_welfare_checks,
    run_welfare_check,
)
from standfast.welfare_near_miss import (
    get_near_miss,
    list_near_misses,
    log_near_miss,
    review_near_miss,
)
from standfast.welfare_reports import welfare_summary

m = bind_service

WELFARE_METHODS: MethodTable = {
    "welfare.check": m(run_welfare_check, "snapshot a fatigue window, derive the band"),
    "welfare.list": m(list_welfare_checks, "welfare checks by status, band or member"),
    "welfare.get": m(get_welfare_check, "one check with its actions"),
    "welfare.complete": m(complete_welfare_check, "segregated completion, actions settled"),
    "welfare.cancel": m(cancel_welfare_check, "cancel an open check with a reason"),
    "welfare.action_add": m(add_welfare_action, "raise an action on an open check"),
    "welfare.action_done": m(complete_welfare_action, "action done with evidence, segregated"),
    "welfare.action_cancel": m(cancel_welfare_action, "cancel an open action with a reason"),
    "welfare.summary": m(welfare_summary, "open bands, overdue actions, unchecked crew"),
    "near_miss.log": m(log_near_miss, "log a near miss for segregated review"),
    "near_miss.list": m(list_near_misses, "near misses by status, severity or category"),
    "near_miss.get": m(get_near_miss, "one near miss"),
    "near_miss.review": m(review_near_miss, "segregated review or close with notes"),
    "design_check.open": m(open_design_check, "open a check, checker not the designer"),
    "design_check.list": m(list_design_checks, "design checks by status, design or checker"),
    "design_check.get": m(get_design_check, "one check with findings"),
    "design_check.finding_add": m(add_design_finding, "raise a finding, checker only"),
    "design_check.finding_resolve": m(
        resolve_design_finding, "resolve a finding or accept a non-critical one"
    ),
    "design_check.decide": m(decide_design_check, "sign off or reject, verdict derived"),
    "design_check.cancel": m(cancel_design_check, "cancel an open check with a reason"),
    "design_check.summary": m(design_check_summary, "critical findings, stale, unchecked"),
    "slotting.plan": m(create_slotting_plan, "suggest transfers covering pick shortfalls"),
    "slotting.list": m(list_slotting_plans, "slotting plans by status or yard"),
    "slotting.get": m(get_slotting_plan, "one plan with lines"),
    "slotting.apply": m(apply_slotting_plan, "apply as draft transfers, segregated"),
    "slotting.archive": m(archive_slotting_plan, "archive a draft plan"),
    "slotting.frequency": m(pick_frequency, "exact pick events and quantity per component"),
    "slotting.summary": m(slotting_summary, "plans by status and draft volume"),
}
