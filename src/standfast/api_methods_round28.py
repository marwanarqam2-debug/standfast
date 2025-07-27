"""Round-28 JSON-RPC methods: quality audits and onboarding.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged."""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.onboarding import (
    activate_case,
    approve_case,
    get_case,
    list_cases,
    onboarding_summary,
    open_case,
    record_check,
    reject_case,
    withdraw_case,
)
from standfast.quality_audit_findings import (
    add_action,
    add_finding,
    cancel_action,
    close_finding,
    complete_action,
    list_findings,
    overdue_actions,
    verify_action,
)
from standfast.quality_audit_reports import audit_summary, audit_trend
from standfast.quality_audits import (
    cancel_audit,
    close_audit,
    complete_audit,
    get_audit,
    list_audits,
    schedule_audit,
    start_audit,
)

m = bind_service

ROUND28_METHODS: MethodTable = {
    "quality_audit.list": m(list_audits, "quality audits"),
    "quality_audit.get": m(
        get_audit, "one audit with findings and actions", rename={"audit_id": "id"}
    ),
    "quality_audit.schedule": m(schedule_audit, "schedule an audit against one scope"),
    "quality_audit.start": m(start_audit, "start a scheduled audit", rename={"audit_id": "id"}),
    "quality_audit.finding_add": m(
        add_finding, "raise a finding on an in-progress audit", rename={"audit_id": "id"}
    ),
    "quality_audit.findings": m(list_findings, "audit findings"),
    "quality_audit.action_add": m(add_action, "assign a corrective action"),
    "quality_audit.action_complete": m(complete_action, "complete a corrective action"),
    "quality_audit.action_verify": m(verify_action, "verify a completed action (segregated)"),
    "quality_audit.action_cancel": m(cancel_action, "cancel a corrective action"),
    "quality_audit.finding_close": m(close_finding, "close or accept a finding"),
    "quality_audit.complete": m(
        complete_audit, "complete audit fieldwork", rename={"audit_id": "id"}
    ),
    "quality_audit.close": m(
        close_audit, "close a completed audit (segregated)", rename={"audit_id": "id"}
    ),
    "quality_audit.cancel": m(cancel_audit, "cancel a live audit", rename={"audit_id": "id"}),
    "quality_audit.overdue_actions": m(overdue_actions, "corrective actions past due"),
    "quality_audit.summary": m(audit_summary, "audit position and rates"),
    "quality_audit.trend": m(audit_trend, "findings by month and category"),
    "onboarding.list": m(list_cases, "onboarding cases"),
    "onboarding.get": m(get_case, "one case with checks", rename={"case_id": "id"}),
    "onboarding.open": m(open_case, "open an onboarding case"),
    "onboarding.check": m(
        record_check, "record a credit, insurance or survey check", rename={"case_id": "id"}
    ),
    "onboarding.approve": m(approve_case, "approve a case (segregated)", rename={"case_id": "id"}),
    "onboarding.reject": m(reject_case, "reject a case (segregated)", rename={"case_id": "id"}),
    "onboarding.withdraw": m(withdraw_case, "opener withdraws a case", rename={"case_id": "id"}),
    "onboarding.activate": m(
        activate_case, "create customer and site atomically", rename={"case_id": "id"}
    ),
    "onboarding.summary": m(onboarding_summary, "onboarding funnel"),
}
