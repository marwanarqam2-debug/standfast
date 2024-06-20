"""Customer service requests: the ask, its SLA, and its outcome.

A request records what the customer asked for before anyone acts.
Its SLA due date is frozen at creation from the kind's target
(overridable per request, stated on the record), so later target
changes never rewrite history. Triage acknowledges; conversion
turns the request into real work -- a scheduled job for
inspection/repair/collection/off-hire, a hire extension variation
for extend -- and links the outcome. A request converts once;
completed, cancelled and rejected are terminal.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import StateError, ValidationError
from standfast.hire_variations import extend_hire
from standfast.jobs import JOB_KINDS, schedule_job
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_text,
)

REQUEST_KINDS = ("extend", "off_hire", "inspection", "repair", "collection", "other")
REQUEST_PRIORITIES = ("low", "normal", "high", "urgent")
REQUEST_STATUSES = ("new", "triaged", "scheduled", "completed", "cancelled", "rejected")
OPEN_STATUSES = ("new", "triaged", "scheduled")
TERMINAL_STATUSES = ("completed", "cancelled", "rejected")

# Default SLA targets in calendar days from the requested date.
SLA_DAYS: dict[str, int] = {
    "extend": 2,
    "off_hire": 5,
    "inspection": 7,
    "repair": 3,
    "collection": 5,
    "other": 5,
}
# Urgent requests halve the target (rounded up, minimum same day);
# low priority doubles it. Stated here once.
_PRIORITY_FACTOR: dict[str, tuple[int, int]] = {
    "urgent": (1, 2),
    "high": (3, 4),
    "normal": (1, 1),
    "low": (2, 1),
}
_JOB_KIND: dict[str, str] = {
    "off_hire": "dismantle",
    "inspection": "inspect",
    "repair": "repair",
    "collection": "collect",
}


def sla_days_for(kind: str, priority: str) -> int:
    base = SLA_DAYS[kind]
    numerator, denominator = _PRIORITY_FACTOR[priority]
    return -(-base * numerator // denominator)


def _request_row(conn: sqlite3.Connection, request_id: int, *, as_of: date) -> Row:
    row = require_row(
        conn,
        "SELECT r.*, c.name AS customer_name, h.reference AS hire_reference,"
        " j.reference AS job_reference FROM service_requests r"
        " JOIN customers c ON c.id = r.customer_id"
        " LEFT JOIN hires h ON h.id = r.hire_id"
        " LEFT JOIN jobs j ON j.id = r.scheduled_job_id WHERE r.id = ?",
        (request_id,),
        f"service request {request_id} does not exist",
        code="service_request_not_found",
    )
    return decorate_request(row, as_of=as_of)


def decorate_request(row: Row, *, as_of: date) -> Row:
    due = date.fromisoformat(str(row["sla_due_on"]))
    requested = date.fromisoformat(str(row["requested_on"]))
    row["age_days"] = (as_of - requested).days
    if row["status"] in OPEN_STATUSES:
        row["sla_state"] = "breached" if due < as_of else "within_sla"
        row["days_to_sla"] = (due - as_of).days
    elif row["status"] == "completed" and row["completed_on"]:
        completed = date.fromisoformat(str(row["completed_on"]))
        row["sla_state"] = "met" if completed <= due else "missed"
        row["days_to_sla"] = (due - completed).days
    else:
        row["sla_state"] = "closed"
        row["days_to_sla"] = None
    return row


def create_request(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    kind: str,
    title: str,
    hire_id: int | None = None,
    site_id: int | None = None,
    priority: str = "normal",
    description: str | None = None,
    requested_on: date | None = None,
    requested_by: str | None = None,
    sla_days: int | None = None,
    extend_to_date: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, REQUEST_KINDS, field="request kind")
    clean_priority = require_choice(priority, REQUEST_PRIORITIES, field="priority")
    clean_title = require_text(title, field="title")
    if clean_kind == "extend":
        if hire_id is None:
            raise ValidationError(
                "an extend request needs the hire to extend", code="request_hire_required"
            )
        if extend_to_date is None:
            raise ValidationError(
                "an extend request needs --extend-to-date", code="request_extend_date_required"
            )
    elif extend_to_date is not None:
        raise ValidationError(
            "only extend requests carry an extend-to date", code="request_extend_date_invalid"
        )
    effective_sla = sla_days_for(clean_kind, clean_priority) if sla_days is None else sla_days
    if not 0 <= effective_sla <= 365:
        raise ValidationError("SLA days must be between 0 and 365", code="sla_days_invalid")
    requested = requested_on or date.today()
    due = requested + timedelta(days=effective_sla)
    with db.transaction() as conn:
        customer = require_row(
            conn,
            "SELECT * FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        if hire_id is not None:
            hire = require_row(
                conn,
                "SELECT * FROM hires WHERE id = ?",
                (hire_id,),
                f"hire {hire_id} does not exist",
                code="hire_not_found",
            )
            if int(hire["customer_id"]) != customer_id:
                raise ValidationError(
                    f"hire {hire['reference']} belongs to customer"
                    f" {hire['customer_id']}, not {customer['name']}",
                    code="request_customer_mismatch",
                )
            if site_id is None and hire["site_id"] is not None:
                site_id = int(hire["site_id"])
        if site_id is not None:
            site = require_row(
                conn,
                "SELECT * FROM sites WHERE id = ?",
                (site_id,),
                f"site {site_id} does not exist",
                code="site_not_found",
            )
            if int(site["customer_id"]) != customer_id:
                raise ValidationError(
                    "site belongs to a different customer", code="request_site_mismatch"
                )
        cursor = conn.execute(
            "INSERT INTO service_requests (reference, customer_id, hire_id, site_id,"
            " kind, priority, title, description, requested_on, requested_by,"
            " sla_due_on, sla_days, extend_to_date, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                hire_id,
                site_id,
                clean_kind,
                clean_priority,
                clean_title,
                optional_text(description, field="description"),
                requested.isoformat(),
                optional_text(requested_by, field="requested by", max_length=100),
                due.isoformat(),
                effective_sla,
                extend_to_date.isoformat() if extend_to_date else None,
                actor,
                db.now_iso(),
            ),
        )
        request_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "service_requests", request_id, "REQ")
        db.audit(
            conn,
            actor=actor,
            action="service_request.create",
            entity_type="service_request",
            entity_id=request_id,
            detail={
                "reference": reference,
                "kind": clean_kind,
                "priority": clean_priority,
                "sla_due_on": due.isoformat(),
            },
        )
        row = _request_row(conn, request_id, as_of=requested)
    return row


def get_request(db: Database, request_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return _request_row(conn, request_id, as_of=as_of or date.today())


def list_requests(
    db: Database,
    *,
    status: str | None = None,
    kind: str | None = None,
    customer_id: int | None = None,
    as_of: date | None = None,
) -> list[Row]:
    effective = as_of or date.today()
    rows = filtered_rows(
        db,
        "SELECT r.*, c.name AS customer_name, h.reference AS hire_reference,"
        " j.reference AS job_reference FROM service_requests r"
        " JOIN customers c ON c.id = r.customer_id"
        " LEFT JOIN hires h ON h.id = r.hire_id"
        " LEFT JOIN jobs j ON j.id = r.scheduled_job_id",
        filters={
            "r.status = ?": choice_or_none(status, REQUEST_STATUSES, field="status"),
            "r.kind = ?": choice_or_none(kind, REQUEST_KINDS, field="request kind"),
            "r.customer_id = ?": customer_id,
        },
        suffix=" ORDER BY r.sla_due_on, r.id",
    )
    return [decorate_request(row, as_of=effective) for row in rows]


def _transition(
    db: Database,
    *,
    actor: str,
    request_id: int,
    from_statuses: tuple[str, ...],
    action: str,
    updates: dict[str, object],
    detail: dict[str, object] | None = None,
    as_of: date | None = None,
) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = _request_row(conn, request_id, as_of=as_of or date.today())
        if row["status"] not in from_statuses:
            raise StateError(
                f"request {row['reference']} is {row['status']};"
                f" {action} needs {'/'.join(from_statuses)}",
                code="request_transition_invalid",
            )
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE service_requests SET {assignments} WHERE id = ?",  # noqa: S608
            (*updates.values(), request_id),
        )
        db.audit(
            conn,
            actor=actor,
            action=f"service_request.{action}",
            entity_type="service_request",
            entity_id=request_id,
            detail={"reference": row["reference"], **(detail or {})},
        )
        updated = _request_row(conn, request_id, as_of=as_of or date.today())
    return updated


def triage_request(db: Database, *, actor: str, request_id: int) -> Row:
    return _transition(
        db,
        actor=actor,
        request_id=request_id,
        from_statuses=("new",),
        action="triage",
        updates={"status": "triaged", "triaged_by": actor, "triaged_at": db.now_iso()},
    )


def complete_request(
    db: Database,
    *,
    actor: str,
    request_id: int,
    completed_on: date | None = None,
    outcome_notes: str | None = None,
) -> Row:
    effective = completed_on or date.today()
    return _transition(
        db,
        actor=actor,
        request_id=request_id,
        from_statuses=OPEN_STATUSES,
        action="complete",
        updates={
            "status": "completed",
            "completed_on": effective.isoformat(),
            "completed_by": actor,
            "outcome_notes": optional_text(outcome_notes, field="outcome notes"),
        },
        as_of=effective,
    )


def cancel_request(db: Database, *, actor: str, request_id: int, reason: str) -> Row:
    clean_reason = require_text(reason, field="reason", max_length=500)
    return _transition(
        db,
        actor=actor,
        request_id=request_id,
        from_statuses=OPEN_STATUSES,
        action="cancel",
        updates={
            "status": "cancelled",
            "cancelled_on": date.today().isoformat(),
            "cancel_reason": clean_reason,
        },
        detail={"reason": clean_reason},
    )


def reject_request(db: Database, *, actor: str, request_id: int, reason: str) -> Row:
    clean_reason = require_text(reason, field="reason", max_length=500)
    return _transition(
        db,
        actor=actor,
        request_id=request_id,
        from_statuses=("new", "triaged"),
        action="reject",
        updates={
            "status": "rejected",
            "rejected_on": date.today().isoformat(),
            "reject_reason": clean_reason,
        },
        detail={"reason": clean_reason},
    )


def convert_request(
    db: Database,
    *,
    actor: str,
    request_id: int,
    scheduled_date: date | None = None,
    start_time: str = "08:00",
    end_time: str = "10:00",
    crew_id: int | None = None,
    vehicle_id: int | None = None,
    job_kind: str | None = None,
) -> Row:
    """Turn a triaged/new request into a job or a hire extension.

    Extend requests apply the extension variation and complete.
    Other kinds schedule a job of the mapped kind (``other`` needs
    an explicit ``job_kind``) and move to ``scheduled``; completing
    the job does not auto-complete the request -- the outcome is
    recorded explicitly so SLA measurement stays honest.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = _request_row(conn, request_id, as_of=date.today())
        if row["status"] not in ("new", "triaged"):
            raise StateError(
                f"request {row['reference']} is {row['status']} and cannot convert",
                code="request_transition_invalid",
            )
        if row["scheduled_job_id"] is not None or row["converted_hire_id"] is not None:
            raise StateError(
                f"request {row['reference']} has already converted",
                code="request_already_converted",
            )
        kind = str(row["kind"])
        if kind == "extend":
            hire_id = int(row["hire_id"])
            extend_hire(
                db,
                actor=actor,
                hire_id=hire_id,
                new_expected_end=date.fromisoformat(str(row["extend_to_date"])),
                reason=f"service request {row['reference']}",
            )
            conn.execute(
                "UPDATE service_requests SET status = 'completed',"
                " converted_hire_id = ?, completed_on = ?, completed_by = ?"
                " WHERE id = ?",
                (hire_id, date.today().isoformat(), actor, request_id),
            )
            detail: dict[str, object] = {"converted_hire_id": hire_id}
        else:
            if scheduled_date is None:
                raise ValidationError(
                    "converting to a job needs --scheduled-date",
                    code="request_schedule_required",
                )
            mapped = _JOB_KIND.get(kind)
            if mapped is None:
                if job_kind is None:
                    raise ValidationError(
                        "an 'other' request needs --job-kind to convert",
                        code="request_job_kind_required",
                    )
                mapped = require_choice(job_kind, JOB_KINDS, field="job kind")
            elif job_kind is not None and job_kind != mapped:
                raise ValidationError(
                    f"a {kind} request converts to a {mapped} job, not {job_kind}",
                    code="request_job_kind_mismatch",
                )
            job = schedule_job(
                db,
                actor=actor,
                kind=mapped,
                scheduled_date=scheduled_date,
                start_time=start_time,
                end_time=end_time,
                hire_id=int(row["hire_id"]) if row["hire_id"] is not None else None,
                customer_id=int(row["customer_id"]),
                site_id=int(row["site_id"]) if row["site_id"] is not None else None,
                crew_id=crew_id,
                vehicle_id=vehicle_id,
                notes=f"From service request {row['reference']}: {row['title']}",
            )
            conn.execute(
                "UPDATE service_requests SET status = 'scheduled',"
                " scheduled_job_id = ? WHERE id = ?",
                (int(job["id"]), request_id),
            )
            detail = {"scheduled_job_id": int(job["id"]), "job_kind": mapped}
        db.audit(
            conn,
            actor=actor,
            action="service_request.convert",
            entity_type="service_request",
            entity_id=request_id,
            detail={"reference": row["reference"], "kind": kind, **detail},
        )
        updated = _request_row(conn, request_id, as_of=date.today())
    return updated


def request_counts(conn: sqlite3.Connection) -> Row:
    row = fetch_one(
        conn,
        "SELECT COUNT(*) AS total,"
        " SUM(CASE WHEN status IN ('new', 'triaged', 'scheduled') THEN 1 ELSE 0 END)"
        "   AS open_count"
        " FROM service_requests",
    )
    assert row is not None
    return row
