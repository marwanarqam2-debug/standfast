"""Customer onboarding: checks, segregated approval, activation.

A case holds a prospective customer's details while three
checks are recorded -- credit check, insurance certificate,
site survey. The latest record of each kind is the one that
counts, so a failed check can be re-run and superseded without
erasing the failure. Approval requires every check kind to
stand at pass or waived (a waiver cites its evidence) and is
segregated from the opener. Activation creates the customer
and, when named, the first site inside the same transaction as
the case update: either the account exists whole or not at
all. Rejection is likewise segregated and creates nothing.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.catalogue import create_customer, create_site
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    clean_email,
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_payment_terms_days,
    require_status,
    require_text,
)

CASE_STATUSES = ("open", "in_checks", "approved", "rejected", "activated", "withdrawn")
CHECK_KINDS = ("credit_check", "insurance_certificate", "site_survey")
CHECK_OUTCOMES = ("pass", "fail", "waived")
LIVE_STATUSES = ("open", "in_checks")

_CASE_SELECT = (
    "SELECT o.*, c.name AS customer_name, s.name AS activated_site_name"
    " FROM onboarding_cases o"
    " LEFT JOIN customers c ON c.id = o.customer_id"
    " LEFT JOIN sites s ON s.id = o.site_id"
)


def _case_row(conn: sqlite3.Connection, case_id: int) -> Row:
    return require_row(
        conn,
        _CASE_SELECT + " WHERE o.id = ?",
        (case_id,),
        f"onboarding case {case_id} does not exist",
        code="onboarding_case_not_found",
    )


def _latest_checks(conn: sqlite3.Connection, case_id: int) -> dict[str, Row]:
    rows = fetch_all(
        conn,
        "SELECT * FROM onboarding_checks WHERE case_id = ? ORDER BY id",
        (case_id,),
    )
    latest: dict[str, Row] = {}
    for row in rows:
        latest[str(row["check_kind"])] = row
    return latest


def open_case(
    db: Database,
    *,
    actor: str,
    company_name: str,
    opened_on: date,
    contact_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    requested_credit_limit_cents: int = 0,
    payment_terms_days: int = 30,
    site_name: str | None = None,
    site_address: str | None = None,
    site_access_notes: str | None = None,
    notes: str | None = None,
) -> Row:
    """Open an onboarding case; no customer exists yet."""
    actor = require_actor(actor)
    clean_name = require_text(company_name, field="company name")
    clean_email_value = clean_email(email)
    require_non_negative_int(requested_credit_limit_cents, field="requested credit limit")
    require_payment_terms_days(payment_terms_days)
    clean_site = optional_text(site_name, field="site name")
    if clean_site is None and (site_address is not None or site_access_notes is not None):
        raise ValidationError("site details need a site name", code="onboarding_site_name_required")
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO onboarding_cases (reference, company_name, contact_name,"
            " email, phone, address, requested_credit_limit_cents,"
            " payment_terms_days, site_name, site_address, site_access_notes,"
            " opened_by, opened_on, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                optional_text(contact_name, field="contact name"),
                clean_email_value,
                optional_text(phone, field="phone", max_length=50),
                optional_text(address, field="address"),
                requested_credit_limit_cents,
                payment_terms_days,
                clean_site,
                optional_text(site_address, field="site address"),
                optional_text(site_access_notes, field="site access notes"),
                actor,
                opened_on.isoformat(),
                optional_text(notes, field="case notes"),
                db.now_iso(),
            ),
        )
        case_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "onboarding_cases", case_id, "OB")
        db.audit(
            conn,
            actor,
            "onboarding.open",
            "onboarding_case",
            case_id,
            {"reference": reference, "company_name": clean_name},
        )
        return _case_row(conn, case_id)


def get_case(db: Database, case_id: int) -> Row:
    with db.read() as conn:
        case = _case_row(conn, case_id)
        case["checks"] = fetch_all(
            conn,
            "SELECT * FROM onboarding_checks WHERE case_id = ? ORDER BY id",
            (case_id,),
        )
        latest = _latest_checks(conn, case_id)
        case["check_status"] = {
            kind: (str(latest[kind]["outcome"]) if kind in latest else "missing")
            for kind in CHECK_KINDS
        }
    return case


def list_cases(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, CASE_STATUSES, field="case status")
    return filtered_rows(
        db,
        _CASE_SELECT,
        filters={"o.status = ?": status},
        suffix=" ORDER BY o.opened_on, o.id",
    )


def record_check(
    db: Database,
    *,
    actor: str,
    case_id: int,
    check_kind: str,
    outcome: str,
    detail: str,
    checked_on: date,
    evidence_ref: str | None = None,
) -> Row:
    """Record one check; the latest record of each kind counts."""
    actor = require_actor(actor)
    clean_kind = require_choice(check_kind, CHECK_KINDS, field="check kind")
    clean_outcome = require_choice(outcome, CHECK_OUTCOMES, field="check outcome")
    clean_detail = require_text(detail, field="check detail")
    clean_evidence = optional_text(evidence_ref, field="evidence reference")
    if clean_outcome == "waived" and clean_evidence is None:
        raise ValidationError(
            "a waived check must cite the evidence for the waiver",
            code="onboarding_waiver_evidence_required",
        )
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            LIVE_STATUSES,
            f"case {case['reference']} is {case['status']}; checks are recorded while it is live",
            code="onboarding_transition_invalid",
        )
        if checked_on.isoformat() < str(case["opened_on"]):
            raise ValidationError(
                f"check date {checked_on.isoformat()} is before the case"
                f" opened {case['opened_on']}",
                code="onboarding_check_early",
            )
        cursor = conn.execute(
            "INSERT INTO onboarding_checks (case_id, check_kind, outcome, detail,"
            " evidence_ref, checked_by, checked_on, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                case_id,
                clean_kind,
                clean_outcome,
                clean_detail,
                clean_evidence,
                actor,
                checked_on.isoformat(),
                db.now_iso(),
            ),
        )
        check_id = int(cursor.lastrowid or 0)
        if str(case["status"]) == "open":
            conn.execute(
                "UPDATE onboarding_cases SET status = 'in_checks' WHERE id = ?",
                (case_id,),
            )
        db.audit(
            conn,
            actor,
            "onboarding.check",
            "onboarding_case",
            case_id,
            {"check_id": check_id, "check_kind": clean_kind, "outcome": clean_outcome},
        )
        return require_row(
            conn,
            "SELECT * FROM onboarding_checks WHERE id = ?",
            (check_id,),
            "check vanished",
            code="onboarding_check_not_found",
        )


def _require_segregated(case: Row, actor: str, verb: str) -> None:
    if actor == str(case["opened_by"]):
        raise ConflictError(
            f"{actor} opened case {case['reference']} and cannot {verb} it; {verb} is segregated",
            code=f"onboarding_{verb}_segregated",
        )


def approve_case(
    db: Database,
    *,
    actor: str,
    case_id: int,
    approved_on: date,
    approval_notes: str | None = None,
) -> Row:
    """Approve once every check stands at pass or waived."""
    actor = require_actor(actor)
    clean_notes = optional_text(approval_notes, field="approval notes")
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            LIVE_STATUSES,
            f"case {case['reference']} is {case['status']} and cannot be approved",
            code="onboarding_transition_invalid",
        )
        _require_segregated(case, actor, "approve")
        if approved_on.isoformat() < str(case["opened_on"]):
            raise ValidationError(
                f"approval date {approved_on.isoformat()} is before the case"
                f" opened {case['opened_on']}",
                code="onboarding_approve_early",
            )
        latest = _latest_checks(conn, case_id)
        blocking = [
            kind
            for kind in CHECK_KINDS
            if kind not in latest or str(latest[kind]["outcome"]) == "fail"
        ]
        if blocking:
            raise StateError(
                f"case {case['reference']} cannot be approved; checks not"
                f" passing: {', '.join(blocking)}",
                code="onboarding_checks_incomplete",
            )
        conn.execute(
            "UPDATE onboarding_cases SET status = 'approved', approved_by = ?,"
            " approved_on = ?, approval_notes = ? WHERE id = ?",
            (actor, approved_on.isoformat(), clean_notes, case_id),
        )
        db.audit(conn, actor, "onboarding.approve", "onboarding_case", case_id)
        return _case_row(conn, case_id)


def reject_case(db: Database, *, actor: str, case_id: int, rejected_on: date, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="rejection reason")
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            LIVE_STATUSES,
            f"case {case['reference']} is {case['status']} and cannot be rejected",
            code="onboarding_transition_invalid",
        )
        _require_segregated(case, actor, "reject")
        conn.execute(
            "UPDATE onboarding_cases SET status = 'rejected', rejected_by = ?,"
            " rejected_on = ?, rejection_reason = ? WHERE id = ?",
            (actor, rejected_on.isoformat(), clean_reason, case_id),
        )
        db.audit(
            conn,
            actor,
            "onboarding.reject",
            "onboarding_case",
            case_id,
            {"reason": clean_reason},
        )
        return _case_row(conn, case_id)


def withdraw_case(db: Database, *, actor: str, case_id: int, reason: str) -> Row:
    """The opener withdraws a live case; nothing was created."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="withdrawal reason")
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            LIVE_STATUSES,
            f"case {case['reference']} is {case['status']} and cannot be withdrawn",
            code="onboarding_transition_invalid",
        )
        if actor != str(case["opened_by"]):
            raise ConflictError(
                f"only the opener ({case['opened_by']}) can withdraw case {case['reference']}",
                code="onboarding_withdraw_not_opener",
            )
        conn.execute(
            "UPDATE onboarding_cases SET status = 'withdrawn', withdrawn_reason = ? WHERE id = ?",
            (clean_reason, case_id),
        )
        db.audit(
            conn,
            actor,
            "onboarding.withdraw",
            "onboarding_case",
            case_id,
            {"reason": clean_reason},
        )
        return _case_row(conn, case_id)


def activate_case(db: Database, *, actor: str, case_id: int, activated_on: date) -> Row:
    """Create the customer (and named site) and activate, atomically.

    The nested creates join this transaction, so a failure
    anywhere -- including the case update itself -- leaves no
    customer, no site and an unactivated case.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            ("approved",),
            f"case {case['reference']} is {case['status']}; only approved cases activate",
            code="onboarding_transition_invalid",
        )
        if activated_on.isoformat() < str(case["approved_on"]):
            raise ValidationError(
                f"activation date {activated_on.isoformat()} is before the"
                f" approval date {case['approved_on']}",
                code="onboarding_activate_early",
            )
        customer = create_customer(
            db,
            actor=actor,
            name=str(case["company_name"]),
            contact_name=case["contact_name"],
            email=case["email"],
            phone=case["phone"],
            address=case["address"],
            credit_limit_cents=int(case["requested_credit_limit_cents"]),
            payment_terms_days=int(case["payment_terms_days"]),
        )
        site_id: int | None = None
        if case["site_name"] is not None:
            site = create_site(
                db,
                actor=actor,
                customer_id=int(customer["id"]),
                name=str(case["site_name"]),
                address=case["site_address"],
                access_notes=case["site_access_notes"],
            )
            site_id = int(site["id"])
        conn.execute(
            "UPDATE onboarding_cases SET status = 'activated', customer_id = ?,"
            " site_id = ?, activated_by = ?, activated_on = ? WHERE id = ?",
            (customer["id"], site_id, actor, activated_on.isoformat(), case_id),
        )
        db.audit(
            conn,
            actor,
            "onboarding.activate",
            "onboarding_case",
            case_id,
            {"customer_id": customer["id"], "site_id": site_id},
        )
        activated = _case_row(conn, case_id)
        activated["customer"] = customer
        return activated


def onboarding_summary(db: Database, *, as_of: date) -> Row:
    """Case funnel and check outcomes; rates null at zero."""
    with db.read() as conn:
        rows = fetch_all(conn, "SELECT status, COUNT(*) AS n FROM onboarding_cases GROUP BY status")
        checks = fetch_all(
            conn,
            "SELECT check_kind, outcome, COUNT(*) AS n FROM onboarding_checks"
            " GROUP BY check_kind, outcome",
        )
        stale = fetch_all(
            conn,
            "SELECT id, reference, company_name, opened_on FROM onboarding_cases"
            " WHERE status IN ('open', 'in_checks') ORDER BY opened_on, id",
        )
    by_status = {status: 0 for status in CASE_STATUSES}
    for row in rows:
        by_status[str(row["status"])] = int(row["n"])
    by_check = {kind: {outcome: 0 for outcome in CHECK_OUTCOMES} for kind in CHECK_KINDS}
    for row in checks:
        by_check[str(row["check_kind"])][str(row["outcome"])] = int(row["n"])
    decided = by_status["approved"] + by_status["activated"] + by_status["rejected"]
    approved = by_status["approved"] + by_status["activated"]
    return {
        "as_of": as_of.isoformat(),
        "by_status": by_status,
        "checks": by_check,
        "approval_rate_bp": approved * 10_000 // decided if decided else None,
        "live_cases": [
            {
                **row,
                "age_days": (as_of - date.fromisoformat(str(row["opened_on"]))).days,
            }
            for row in stale
        ],
    }
