"""Round-28 JSON-RPC methods: quality audits and onboarding.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged.
"""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_method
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

m = bind_method

ROUND28_METHODS: MethodTable = {
    "quality_audit.list": m(
        list_audits,
        "quality audits",
        params=(("status", "opt_str"), ("scope_kind", "opt_str"), ("auditor", "opt_str")),
    ),
    "quality_audit.get": m(
        get_audit, "one audit with findings and actions", params=(("!id", "req_int"),)
    ),
    "quality_audit.schedule": m(
        schedule_audit,
        "schedule an audit against one scope",
        mutating=True,
        actor=True,
        params=(
            ("title", "req_str"),
            ("scope_kind", "req_str"),
            ("auditor", "req_str"),
            ("scheduled_on", "req_date"),
            ("due_on", "req_date"),
            ("yard_id", "opt_int"),
            ("site_id", "opt_int"),
            ("customer_id", "opt_int"),
            ("process_name", "opt_str"),
            ("notes", "opt_str"),
        ),
    ),
    "quality_audit.start": m(
        start_audit,
        "start a scheduled audit",
        mutating=True,
        actor=True,
        params=(("id", "req_int:audit_id"), ("started_on", "req_date")),
    ),
    "quality_audit.finding_add": m(
        add_finding,
        "raise a finding on an in-progress audit",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:audit_id"),
            ("category", "req_str"),
            ("severity", "req_str"),
            ("description", "req_str"),
            ("requirement_ref", "opt_str"),
            ("incident_id", "opt_int"),
            ("defect_id", "opt_int"),
        ),
    ),
    "quality_audit.findings": m(
        list_findings,
        "audit findings",
        params=(("audit_id", "opt_int"), ("status", "opt_str"), ("severity", "opt_str")),
    ),
    "quality_audit.action_add": m(
        add_action,
        "assign a corrective action",
        mutating=True,
        actor=True,
        params=(
            ("finding_id", "req_int"),
            ("description", "req_str"),
            ("owner", "req_str"),
            ("due_on", "req_date"),
        ),
    ),
    "quality_audit.action_complete": m(
        complete_action,
        "complete a corrective action",
        mutating=True,
        actor=True,
        params=(
            ("action_id", "req_int"),
            ("completed_on", "req_date"),
            ("completion_note", "req_str"),
        ),
    ),
    "quality_audit.action_verify": m(
        verify_action,
        "verify a completed action (segregated)",
        mutating=True,
        actor=True,
        params=(
            ("action_id", "req_int"),
            ("verified_on", "req_date"),
            ("verification_note", "req_str"),
        ),
    ),
    "quality_audit.action_cancel": m(
        cancel_action,
        "cancel a corrective action",
        mutating=True,
        actor=True,
        params=(("action_id", "req_int"), ("reason", "req_str")),
    ),
    "quality_audit.finding_close": m(
        close_finding,
        "close or accept a finding",
        mutating=True,
        actor=True,
        params=(
            ("finding_id", "req_int"),
            ("closed_on", "req_date"),
            ("closure_evidence", "req_str"),
            ("accepted", "opt_bool"),
        ),
    ),
    "quality_audit.complete": m(
        complete_audit,
        "complete audit fieldwork",
        mutating=True,
        actor=True,
        params=(("id", "req_int:audit_id"), ("completed_on", "req_date")),
    ),
    "quality_audit.close": m(
        close_audit,
        "close a completed audit (segregated)",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:audit_id"),
            ("closed_on", "req_date"),
            ("closure_notes", "opt_str"),
        ),
    ),
    "quality_audit.cancel": m(
        cancel_audit,
        "cancel a live audit",
        mutating=True,
        actor=True,
        params=(("id", "req_int:audit_id"), ("reason", "req_str")),
    ),
    "quality_audit.overdue_actions": m(
        overdue_actions,
        "corrective actions past due",
        params=(("as_of", "req_date"),),
    ),
    "quality_audit.summary": m(
        audit_summary, "audit position and rates", params=(("as_of", "req_date"),)
    ),
    "quality_audit.trend": m(
        audit_trend,
        "findings by month and category",
        params=(("date_from", "req_date"), ("date_to", "req_date")),
    ),
    "onboarding.list": m(list_cases, "onboarding cases", params=(("status", "opt_str"),)),
    "onboarding.get": m(get_case, "one case with checks", params=(("!id", "req_int"),)),
    "onboarding.open": m(
        open_case,
        "open an onboarding case",
        mutating=True,
        actor=True,
        params=(
            ("company_name", "req_str"),
            ("opened_on", "req_date"),
            ("contact_name", "opt_str"),
            ("email", "opt_str"),
            ("phone", "opt_str"),
            ("address", "opt_str"),
            ("requested_credit_limit_cents", "opt_int_or:0"),
            ("payment_terms_days", "opt_int_or:30"),
            ("site_name", "opt_str"),
            ("site_address", "opt_str"),
            ("site_access_notes", "opt_str"),
            ("notes", "opt_str"),
        ),
    ),
    "onboarding.check": m(
        record_check,
        "record a credit, insurance or survey check",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:case_id"),
            ("check_kind", "req_str"),
            ("outcome", "req_str"),
            ("detail", "req_str"),
            ("checked_on", "req_date"),
            ("evidence_ref", "opt_str"),
        ),
    ),
    "onboarding.approve": m(
        approve_case,
        "approve a case (segregated)",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:case_id"),
            ("approved_on", "req_date"),
            ("approval_notes", "opt_str"),
        ),
    ),
    "onboarding.reject": m(
        reject_case,
        "reject a case (segregated)",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:case_id"),
            ("rejected_on", "req_date"),
            ("reason", "req_str"),
        ),
    ),
    "onboarding.withdraw": m(
        withdraw_case,
        "opener withdraws a case",
        mutating=True,
        actor=True,
        params=(("id", "req_int:case_id"), ("reason", "req_str")),
    ),
    "onboarding.activate": m(
        activate_case,
        "create customer and site atomically",
        mutating=True,
        actor=True,
        params=(("id", "req_int:case_id"), ("activated_on", "req_date")),
    ),
    "onboarding.summary": m(
        onboarding_summary, "onboarding funnel", params=(("as_of", "req_date"),)
    ),
}
