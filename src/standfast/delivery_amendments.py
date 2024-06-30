"""Amending a delivery: reschedule, fail, cancel.

Split from :mod:`standfast.delivery_lifecycle` at the happy-path seam:
that module moves a trip forward, this one changes or ends it. A
failed trip still travelled, so its charge stands (waiting time can
be settled into it); a cancelled trip never left, so only a planned
delivery can cancel -- a loaded one must unload or fail instead.
"""

from __future__ import annotations

from datetime import date

from standfast.deliveries import delivery_row
from standfast.delivery_conflicts import check_delivery_conflicts
from standfast.delivery_driver import check_driver
from standfast.delivery_lifecycle import (
    check_delivery_transition,
    reprice_waiting,
)
from standfast.errors import StateError
from standfast.jobs import check_crew_vehicle
from standfast.store import Database, Row
from standfast.validate import parse_time, require_actor, require_text, require_time_range


def fail_delivery(
    db: Database,
    *,
    actor: str,
    delivery_id: int,
    reason: str,
    waiting_minutes: int | None = None,
) -> Row:
    """Mark a live delivery failed: site closed, access refused, breakdown.

    The reason is mandatory -- it is what the customer dispute will be
    about. The charge stands, repriced for actual waiting time when
    given, because the vehicle still made the trip.
    """
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="failure reason")
    with db.transaction() as conn:
        delivery = delivery_row(conn, delivery_id)
        check_delivery_transition(delivery, "failed")
        pricing = reprice_waiting(delivery, waiting_minutes)
        conn.execute(
            "UPDATE deliveries SET status = 'failed', failed_reason = ?,"
            " waiting_minutes = ?, distance_charge_cents = ?,"
            " waiting_charge_cents = ?, charge_cents = ? WHERE id = ?",
            (
                clean_reason,
                pricing["waiting_minutes"],
                pricing["distance_charge_cents"],
                pricing["waiting_charge_cents"],
                pricing["charge_cents"],
                delivery_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="delivery.fail",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={
                "reference": delivery["reference"],
                "from": delivery["status"],
                "reason": clean_reason,
                "charge_cents": pricing["charge_cents"],
            },
        )
        return delivery_row(conn, delivery_id)


def cancel_delivery(db: Database, *, actor: str, delivery_id: int, reason: str) -> Row:
    """Cancel a planned delivery before anything is loaded.

    Cancelling frees the vehicle and driver slots. A loaded delivery
    cannot cancel: unload it first, or fail it if it went out.
    """
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        delivery = delivery_row(conn, delivery_id)
        check_delivery_transition(delivery, "cancelled")
        conn.execute(
            "UPDATE deliveries SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, delivery_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="delivery.cancel",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={"reference": delivery["reference"], "reason": clean_reason},
        )
        return delivery_row(conn, delivery_id)


def reschedule_delivery(
    db: Database,
    *,
    actor: str,
    delivery_id: int,
    scheduled_date: date,
    window_start: str,
    window_end: str,
    vehicle_id: int | None = None,
    driver_member_id: int | None = None,
) -> Row:
    """Move a planned delivery; conflicts are re-checked for the new slot.

    Vehicle and driver may be reassigned in the same move. Loaded or
    finished deliveries cannot reschedule -- the load is already on a
    vehicle, or history.
    """
    actor = require_actor(actor)
    clean_start = parse_time(window_start, field="window start")
    clean_end = parse_time(window_end, field="window end")
    require_time_range(clean_start, clean_end)
    with db.transaction() as conn:
        delivery = delivery_row(conn, delivery_id)
        if delivery["status"] != "planned":
            raise StateError(
                f"delivery {delivery['reference']} is {delivery['status']}; only "
                "planned deliveries can be rescheduled",
                code="delivery_transition_invalid",
            )
        chosen_vehicle = vehicle_id if vehicle_id is not None else delivery["vehicle_id"]
        chosen_driver = (
            driver_member_id if driver_member_id is not None else delivery["driver_member_id"]
        )
        check_crew_vehicle(
            conn,
            None,
            int(chosen_vehicle) if chosen_vehicle is not None else None,
            scheduled_date,
        )
        check_driver(
            conn,
            int(chosen_driver) if chosen_driver is not None else None,
            vehicle_id=int(chosen_vehicle) if chosen_vehicle is not None else None,
            on_date=scheduled_date,
        )
        check_delivery_conflicts(
            conn,
            scheduled_date=scheduled_date,
            window_start=clean_start,
            window_end=clean_end,
            vehicle_id=int(chosen_vehicle) if chosen_vehicle is not None else None,
            driver_member_id=int(chosen_driver) if chosen_driver is not None else None,
            exclude_delivery_id=delivery_id,
            linked_job_id=int(delivery["job_id"]) if delivery["job_id"] is not None else None,
        )
        conn.execute(
            "UPDATE deliveries SET scheduled_date = ?, window_start = ?,"
            " window_end = ?, vehicle_id = ?, driver_member_id = ? WHERE id = ?",
            (
                scheduled_date.isoformat(),
                clean_start,
                clean_end,
                chosen_vehicle,
                chosen_driver,
                delivery_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="delivery.reschedule",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={
                "reference": delivery["reference"],
                "from": f"{delivery['scheduled_date']} {delivery['window_start']}"
                f"-{delivery['window_end']}",
                "to": f"{scheduled_date.isoformat()} {clean_start}-{clean_end}",
            },
        )
        return delivery_row(conn, delivery_id)


__all__ = ["cancel_delivery", "fail_delivery", "reschedule_delivery"]
