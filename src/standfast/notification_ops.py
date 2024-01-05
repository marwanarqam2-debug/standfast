"""Operations reminders: inspections due, quotes expiring, deliveries.

Split from :mod:`standfast.notification_generators` at the
customer-facing/operations seam; re-exported there so existing
imports keep working.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.notification_generators import _result, _tally
from standfast.notifications import queue_notification
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor


def run_ops_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal reminders: stale timesheets, ageing transfers,
    subcontractor insurance expiring within 30 days (or lapsed),
    cross-hire still on hand past its period end, dead-lettered
    webhook events, and training sessions starting within a week.

    A draft/rejected timesheet whose week has ended, and a submitted
    sheet awaiting approval for over three days, each queue once per
    status. Transfers in transit for over seven days queue once.
    Subcontractor insurance queues once per expiry date, cross-hire
    once per period end, so a renewal or extension re-arms the
    reminder instead of being swallowed by the old dedupe key.
    Recipient is the company email setting; without one, reminders
    are counted as skipped, never queued to nowhere.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    week_ended_before = (as_of - timedelta(days=7)).isoformat()
    submitted_before = (as_of - timedelta(days=3)).isoformat()
    dispatched_before = (as_of - timedelta(days=7)).isoformat()
    insurance_horizon = (as_of + timedelta(days=30)).isoformat()
    with db.transaction() as conn:
        sheets = fetch_all(
            conn,
            "SELECT t.id, t.week_start, t.status, t.submitted_at,"
            " m.name AS member_name FROM timesheets t"
            " JOIN crew_members m ON m.id = t.member_id"
            " WHERE (t.status IN ('draft', 'rejected') AND t.week_start <= ?)"
            " OR (t.status = 'submitted' AND substr(t.submitted_at, 1, 10) <= ?)"
            " ORDER BY t.week_start, t.id",
            (week_ended_before, submitted_before),
        )
        transfers = fetch_all(
            conn,
            "SELECT o.id, o.reference, o.dispatched_at,"
            " fy.name AS from_yard, ty.name AS to_yard,"
            " SUM(l.quantity - l.received_quantity - l.variance_quantity)"
            "  AS in_transit_units"
            " FROM transfer_orders o"
            " JOIN yards fy ON fy.id = o.from_yard_id"
            " JOIN yards ty ON ty.id = o.to_yard_id"
            " JOIN transfer_order_lines l ON l.transfer_order_id = o.id"
            " WHERE o.status IN ('dispatched', 'part_received')"
            " AND substr(o.dispatched_at, 1, 10) <= ?"
            " GROUP BY o.id ORDER BY o.dispatched_at, o.id",
            (dispatched_before,),
        )
        subcontractors = fetch_all(
            conn,
            "SELECT id, reference, name, trade, insurance_expires_on"
            " FROM subcontractors WHERE status = 'active'"
            " AND insurance_expires_on IS NOT NULL"
            " AND insurance_expires_on <= ?"
            " ORDER BY insurance_expires_on, id",
            (insurance_horizon,),
        )
        cross_hires = fetch_all(
            conn,
            "SELECT o.id, o.reference, o.supplier_name, o.period_to,"
            " c.sku AS sku,"
            " o.received_quantity - o.returned_quantity"
            "  - o.written_off_quantity AS units_on_hand"
            " FROM cross_hire_orders o"
            " JOIN components c ON c.id = o.component_id"
            " WHERE o.status IN ('part_received', 'received', 'part_returned')"
            " AND o.period_to < ?"
            " AND o.received_quantity - o.returned_quantity"
            "     - o.written_off_quantity > 0"
            " ORDER BY o.period_to, o.id",
            (as_of.isoformat(),),
        )
        dead_events = fetch_all(
            conn,
            "SELECT e.id, e.event_type, e.last_error, s.name AS subscription_name"
            " FROM webhook_events e"
            " JOIN webhook_subscriptions s ON s.id = e.subscription_id"
            " WHERE e.status = 'dead' ORDER BY e.id",
        )
        sessions = fetch_all(
            conn,
            "SELECT s.id, s.starts_on, s.start_time, s.end_time, s.location,"
            " c.code AS course_code, c.title AS course_title,"
            " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
            "   AND b.status = 'booked') AS booked_count,"
            " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
            "   AND b.status = 'waitlisted') AS waitlist_count"
            " FROM training_sessions s JOIN training_courses c ON c.id = s.course_id"
            " WHERE s.status = 'scheduled' AND s.starts_on >= ? AND s.starts_on <= ?"
            " ORDER BY s.starts_on, s.id",
            (as_of.isoformat(), (as_of + timedelta(days=7)).isoformat()),
        )
        if recipient is None:
            result["skipped_no_recipient"] += (
                len(sheets)
                + len(transfers)
                + len(subcontractors)
                + len(cross_hires)
                + len(dead_events)
                + len(sessions)
            )
            return result
        for sheet in sheets:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="timesheet_overdue",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "timesheet_id": sheet["id"],
                    "member_name": sheet["member_name"],
                    "week_start": sheet["week_start"],
                    "status": sheet["status"],
                    "company_name": company,
                },
                dedupe_key=f"timesheet:{sheet['id']}:overdue:{sheet['status']}",
                entity_type="timesheet",
                entity_id=int(sheet["id"]),
                due_on=as_of.isoformat(),
            )
            _tally(result, queued)
        for transfer in transfers:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="transfer_ageing",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "transfer_reference": transfer["reference"],
                    "from_yard": transfer["from_yard"],
                    "to_yard": transfer["to_yard"],
                    "in_transit_units": transfer["in_transit_units"],
                    "dispatched_at": str(transfer["dispatched_at"])[:10],
                    "company_name": company,
                },
                dedupe_key=f"transfer:{transfer['id']}:ageing",
                entity_type="transfer_order",
                entity_id=int(transfer["id"]),
                due_on=as_of.isoformat(),
            )
            _tally(result, queued)
        for firm in subcontractors:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="subcontractor_insurance_expiring",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "subcontractor_reference": firm["reference"],
                    "subcontractor_name": firm["name"],
                    "trade": firm["trade"],
                    "insurance_expires_on": firm["insurance_expires_on"],
                    "company_name": company,
                },
                dedupe_key=(f"subcontractor:{firm['id']}:insurance:{firm['insurance_expires_on']}"),
                entity_type="subcontractor",
                entity_id=int(firm["id"]),
                due_on=str(firm["insurance_expires_on"]),
            )
            _tally(result, queued)
        for order in cross_hires:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="cross_hire_overdue",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "cross_hire_reference": order["reference"],
                    "supplier_name": order["supplier_name"],
                    "units_on_hand": order["units_on_hand"],
                    "sku": order["sku"],
                    "period_to": order["period_to"],
                    "company_name": company,
                },
                dedupe_key=f"cross_hire:{order['id']}:overdue:{order['period_to']}",
                entity_type="cross_hire_order",
                entity_id=int(order["id"]),
                due_on=str(order["period_to"]),
            )
            _tally(result, queued)
        for event in dead_events:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="webhook_dead_letter",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "subscription_name": event["subscription_name"],
                    "event_id": event["id"],
                    "event_type": event["event_type"],
                    "last_error": event["last_error"] or "unknown",
                    "company_name": company,
                },
                dedupe_key=f"webhook:{event['id']}:dead",
                entity_type="webhook_event",
                entity_id=int(event["id"]),
                due_on=as_of.isoformat(),
            )
            _tally(result, queued)
        for session in sessions:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="training_session_reminder",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "course_code": session["course_code"],
                    "course_title": session["course_title"],
                    "starts_on": session["starts_on"],
                    "start_time": session["start_time"],
                    "end_time": session["end_time"],
                    "location": session["location"] or "the yard",
                    "booked_count": session["booked_count"],
                    "waitlist_count": session["waitlist_count"],
                    "company_name": company,
                },
                dedupe_key=f"training_session:{session['id']}:reminder",
                entity_type="training_session",
                entity_id=int(session["id"]),
                due_on=str(session["starts_on"]),
            )
            _tally(result, queued)
    return result
