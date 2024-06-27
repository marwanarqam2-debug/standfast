"""Operations reminders queued to the company email address.

Split from :mod:`standfast.notification_generators` at the
customer-facing/operations seam; re-exported there so existing
imports keep working. Each reminder kind is one spec row: the query
that finds due work, how a row becomes template variables, and the
dedupe key that makes re-running the generator a no-op. Record
only -- nothing is sent.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from standfast.money import format_money
from standfast.notification_generators import _queue_internal, _result
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor


@dataclass(frozen=True)
class _OpsSpec:
    template_code: str
    entity_type: str
    query: str
    params: Callable[[date], tuple[Any, ...]]
    variables: Callable[[Row, date], dict[str, Any]]
    dedupe_key: Callable[[Row], str]
    due_on: Callable[[Row, date], str]


def _iso(day: date, offset: int = 0) -> str:
    return (day + timedelta(days=offset)).isoformat()


_SPECS: tuple[_OpsSpec, ...] = (
    _OpsSpec(
        "timesheet_overdue",
        "timesheet",
        "SELECT t.id, t.week_start, t.status, m.name AS member_name"
        " FROM timesheets t JOIN crew_members m ON m.id = t.member_id"
        " WHERE (t.status IN ('draft', 'rejected') AND t.week_start <= ?)"
        " OR (t.status = 'submitted' AND substr(t.submitted_at, 1, 10) <= ?)"
        " ORDER BY t.week_start, t.id",
        lambda as_of: (_iso(as_of, -7), _iso(as_of, -3)),
        lambda row, as_of: {
            "timesheet_id": row["id"],
            "member_name": row["member_name"],
            "week_start": row["week_start"],
            "status": row["status"],
        },
        lambda row: f"timesheet:{row['id']}:overdue:{row['status']}",
        lambda row, as_of: as_of.isoformat(),
    ),
    _OpsSpec(
        "transfer_ageing",
        "transfer_order",
        "SELECT o.id, o.reference, o.dispatched_at, fy.name AS from_yard,"
        " ty.name AS to_yard,"
        " SUM(l.quantity - l.received_quantity - l.variance_quantity)"
        "  AS in_transit_units"
        " FROM transfer_orders o"
        " JOIN yards fy ON fy.id = o.from_yard_id"
        " JOIN yards ty ON ty.id = o.to_yard_id"
        " JOIN transfer_order_lines l ON l.transfer_order_id = o.id"
        " WHERE o.status IN ('dispatched', 'part_received')"
        " AND substr(o.dispatched_at, 1, 10) <= ?"
        " GROUP BY o.id ORDER BY o.dispatched_at, o.id",
        lambda as_of: (_iso(as_of, -7),),
        lambda row, as_of: {
            "transfer_reference": row["reference"],
            "from_yard": row["from_yard"],
            "to_yard": row["to_yard"],
            "in_transit_units": row["in_transit_units"],
            "dispatched_at": str(row["dispatched_at"])[:10],
        },
        lambda row: f"transfer:{row['id']}:ageing",
        lambda row, as_of: as_of.isoformat(),
    ),
    _OpsSpec(
        "subcontractor_insurance_expiring",
        "subcontractor",
        "SELECT id, reference, name, trade, insurance_expires_on"
        " FROM subcontractors WHERE status = 'active'"
        " AND insurance_expires_on IS NOT NULL AND insurance_expires_on <= ?"
        " ORDER BY insurance_expires_on, id",
        lambda as_of: (_iso(as_of, 30),),
        lambda row, as_of: {
            "subcontractor_reference": row["reference"],
            "subcontractor_name": row["name"],
            "trade": row["trade"],
            "insurance_expires_on": row["insurance_expires_on"],
        },
        lambda row: f"subcontractor:{row['id']}:insurance:{row['insurance_expires_on']}",
        lambda row, as_of: str(row["insurance_expires_on"]),
    ),
    _OpsSpec(
        "cross_hire_overdue",
        "cross_hire_order",
        "SELECT o.id, o.reference, o.supplier_name, o.period_to, c.sku AS sku,"
        " o.received_quantity - o.returned_quantity - o.written_off_quantity"
        "  AS units_on_hand"
        " FROM cross_hire_orders o JOIN components c ON c.id = o.component_id"
        " WHERE o.status IN ('part_received', 'received', 'part_returned')"
        " AND o.period_to < ?"
        " AND o.received_quantity - o.returned_quantity"
        "     - o.written_off_quantity > 0"
        " ORDER BY o.period_to, o.id",
        lambda as_of: (as_of.isoformat(),),
        lambda row, as_of: {
            "cross_hire_reference": row["reference"],
            "supplier_name": row["supplier_name"],
            "units_on_hand": row["units_on_hand"],
            "sku": row["sku"],
            "period_to": row["period_to"],
        },
        lambda row: f"cross_hire:{row['id']}:overdue:{row['period_to']}",
        lambda row, as_of: str(row["period_to"]),
    ),
    _OpsSpec(
        "webhook_dead_letter",
        "webhook_event",
        "SELECT e.id, e.event_type, e.last_error, s.name AS subscription_name"
        " FROM webhook_events e"
        " JOIN webhook_subscriptions s ON s.id = e.subscription_id"
        " WHERE e.status = 'dead' ORDER BY e.id",
        lambda as_of: (),
        lambda row, as_of: {
            "subscription_name": row["subscription_name"],
            "event_id": row["id"],
            "event_type": row["event_type"],
            "last_error": row["last_error"] or "unknown",
        },
        lambda row: f"webhook:{row['id']}:dead",
        lambda row, as_of: as_of.isoformat(),
    ),
    _OpsSpec(
        "training_session_reminder",
        "training_session",
        "SELECT s.id, s.starts_on, s.start_time, s.end_time, s.location,"
        " c.code AS course_code, c.title AS course_title,"
        " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
        "   AND b.status = 'booked') AS booked_count,"
        " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
        "   AND b.status = 'waitlisted') AS waitlist_count"
        " FROM training_sessions s JOIN training_courses c ON c.id = s.course_id"
        " WHERE s.status = 'scheduled' AND s.starts_on >= ? AND s.starts_on <= ?"
        " ORDER BY s.starts_on, s.id",
        lambda as_of: (as_of.isoformat(), _iso(as_of, 7)),
        lambda row, as_of: {
            "course_code": row["course_code"],
            "course_title": row["course_title"],
            "starts_on": row["starts_on"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "location": row["location"] or "the yard",
            "booked_count": row["booked_count"],
            "waitlist_count": row["waitlist_count"],
        },
        lambda row: f"training_session:{row['id']}:reminder",
        lambda row, as_of: str(row["starts_on"]),
    ),
    _OpsSpec(
        "payroll_due",
        "pay_run",
        "SELECT id, reference, period_start, period_end, pay_date, status,"
        " net_cents FROM pay_runs WHERE status IN ('draft', 'approved')"
        " AND pay_date <= date(?, '+3 days') ORDER BY pay_date, id",
        lambda as_of: (as_of.isoformat(),),
        lambda row, as_of: {
            "pay_run_reference": row["reference"],
            "period_start": row["period_start"],
            "period_end": row["period_end"],
            "pay_date": row["pay_date"],
            "status": row["status"],
            "net_pay": format_money(int(row["net_cents"])),
        },
        lambda row: f"pay_run:{row['id']}:{row['status']}:{row['pay_date']}",
        lambda row, as_of: str(row["pay_date"]),
    ),
    _OpsSpec(
        "erection_step_due",
        "erection_step",
        "SELECT s.id, s.sequence, s.title, s.planned_end, s.status,"
        " s.hold_point, p.reference AS plan_reference, p.name AS plan_name"
        " FROM erection_steps s JOIN erection_plans p ON p.id = s.plan_id"
        " WHERE p.status = 'active' AND s.status IN ('pending', 'in_progress')"
        " AND s.planned_end <= date(?, '+3 days')"
        " ORDER BY s.planned_end, s.id",
        lambda as_of: (as_of.isoformat(),),
        lambda row, as_of: {
            "plan_reference": row["plan_reference"],
            "plan_name": row["plan_name"],
            "sequence": row["sequence"],
            "step_title": row["title"],
            "planned_end": row["planned_end"],
            "state": "overdue" if str(row["planned_end"]) < as_of.isoformat() else "due soon",
            "hold_point_note": (
                "This is a hold point: completion needs an inspection sign-off. "
                if row["hold_point"]
                else ""
            ),
        },
        lambda row: f"erection_step:{row['id']}:{row['status']}:{row['planned_end']}",
        lambda row, as_of: str(row["planned_end"]),
    ),
    _OpsSpec(
        "component_test_due",
        "component",
        "SELECT c.id, c.sku, r.code AS regime_code, r.kind AS test_kind,"
        " r.method, r.interval_days,"
        " (SELECT MAX(t.tested_on) FROM component_tests t"
        "   WHERE t.component_id = c.id AND t.kind = r.kind) AS last_tested_on"
        " FROM test_regimes r JOIN components c"
        "   ON (r.component_id = c.id OR r.category = c.category)"
        " WHERE r.status = 'active' AND c.status = 'active'"
        " AND ((SELECT MAX(t.tested_on) FROM component_tests t"
        "        WHERE t.component_id = c.id AND t.kind = r.kind) IS NULL"
        "      OR date((SELECT MAX(t.tested_on) FROM component_tests t"
        "        WHERE t.component_id = c.id AND t.kind = r.kind),"
        "        '+' || r.interval_days || ' days') <= date(?, '+30 days'))"
        " ORDER BY c.sku, r.code",
        lambda as_of: (as_of.isoformat(),),
        lambda row, as_of: {
            "sku": row["sku"],
            "regime_code": row["regime_code"],
            "test_kind": row["test_kind"],
            "method": row["method"],
            "interval_days": row["interval_days"],
            "next_due_on": (
                "immediately (never tested)"
                if row["last_tested_on"] is None
                else _iso(
                    date.fromisoformat(str(row["last_tested_on"])),
                    int(row["interval_days"]),
                )
            ),
            "state": (
                "overdue"
                if row["last_tested_on"] is None
                or _iso(
                    date.fromisoformat(str(row["last_tested_on"])),
                    int(row["interval_days"]),
                )
                < as_of.isoformat()
                else "due soon"
            ),
        },
        lambda row: (
            f"component_test_due:{row['regime_code']}:{row['id']}:"
            f"{row['last_tested_on'] or 'never'}"
        ),
        lambda row, as_of: as_of.isoformat(),
    ),
    _OpsSpec(
        "driver_licence_expiring",
        "driver_licence",
        "SELECT l.id, l.category, l.licence_number, l.expires_on,"
        " m.name AS member_name FROM driver_licences l"
        " JOIN crew_members m ON m.id = l.member_id"
        " WHERE l.status = 'active' AND l.expires_on <= date(?, '+90 days')"
        " ORDER BY l.expires_on, l.id",
        lambda as_of: (as_of.isoformat(),),
        lambda row, as_of: {
            "member_name": row["member_name"],
            "category": row["category"],
            "licence_number": row["licence_number"],
            "expires_on": row["expires_on"],
            "state": "expired" if str(row["expires_on"]) < as_of.isoformat() else "expiring",
        },
        lambda row: f"driver_licence:{row['id']}:{row['expires_on']}",
        lambda row, as_of: str(row["expires_on"]),
    ),
    _OpsSpec(
        "service_request_sla",
        "service_request",
        "SELECT r.id, r.reference, r.kind, r.priority, r.title, r.sla_due_on,"
        " c.name AS customer_name FROM service_requests r"
        " JOIN customers c ON c.id = r.customer_id"
        " WHERE r.status IN ('new', 'triaged', 'scheduled')"
        " AND r.sla_due_on <= date(?, '+1 day')"
        " ORDER BY r.sla_due_on, r.id",
        lambda as_of: (as_of.isoformat(),),
        lambda row, as_of: {
            "request_reference": row["reference"],
            "request_kind": row["kind"],
            "priority": row["priority"],
            "request_title": row["title"],
            "customer_name": row["customer_name"],
            "sla_due_on": row["sla_due_on"],
            "state": (
                "SLA breached" if str(row["sla_due_on"]) < as_of.isoformat() else "SLA due soon"
            ),
        },
        lambda row: f"service_request:{row['id']}:sla:{row['sla_due_on']}",
        lambda row, as_of: str(row["sla_due_on"]),
    ),
    _OpsSpec(
        "compliance_due",
        "compliance_obligation",
        "SELECT id, reference, kind, title, owner, due_on"
        " FROM compliance_obligations WHERE status = 'open'"
        " AND due_on <= date(?, '+' || warning_days || ' days')"
        " ORDER BY due_on, id",
        lambda as_of: (as_of.isoformat(),),
        lambda row, as_of: {
            "obligation_reference": row["reference"],
            "obligation_kind": row["kind"],
            "obligation_title": row["title"],
            "owner": row["owner"],
            "due_on": row["due_on"],
            "state": "overdue" if str(row["due_on"]) < as_of.isoformat() else "due soon",
        },
        lambda row: f"compliance:{row['id']}:{row['due_on']}",
        lambda row, as_of: str(row["due_on"]),
    ),
)


def _due_rows(conn: sqlite3.Connection, as_of: date) -> list[tuple[_OpsSpec, list[Row]]]:
    return [(spec, fetch_all(conn, spec.query, spec.params(as_of))) for spec in _SPECS]


def run_ops_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal reminders for work that needs chasing.

    Stale timesheets, ageing transfers, subcontractor insurance
    expiring within 30 days (or lapsed), cross-hire still on hand
    past its period end, dead-lettered webhook events, and training
    sessions starting within a week, unpaid pay runs near their pay date,
    erection steps due or overdue, and compliance obligations
    overdue or inside their warning window. Dedupe keys re-arm when the
    underlying fact changes (a renewal, an extension, a new status)
    instead of being swallowed by the old key. Recipient is the
    company email setting; without one, reminders are counted as
    skipped, never queued to nowhere.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    with db.transaction() as conn:
        due = _due_rows(conn, as_of)
        if recipient is None:
            result["skipped_no_recipient"] += sum(len(rows) for _spec, rows in due)
            return result
        for spec, rows in due:
            for row in rows:
                _queue_internal(
                    conn,
                    db,
                    actor=actor,
                    recipient=recipient,
                    template_code=spec.template_code,
                    variables={**spec.variables(row, as_of), "company_name": company},
                    dedupe_key=spec.dedupe_key(row),
                    entity_type=spec.entity_type,
                    entity_id=int(row["id"]),
                    due_on=spec.due_on(row, as_of),
                    result=result,
                )
    return result
