"""Subcontractor capacity: stated crews beside issued work.

Capacity is a statement, not a booking: the calendar compares
it with issued work and names overcommitment instead of hiding
it. Where no capacity was stated the row says so -- unstated is
not zero, and not infinite either.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.subcontractors import _subcontractor_row
from standfast.validate import optional_text, require_actor


def set_capacity(
    db: Database,
    *,
    actor: str,
    subcontractor_id: int,
    capacity_date: date,
    crews_available: int,
    notes: str | None = None,
) -> Row:
    """State (or restate) crews available on a date; audited either way."""
    actor = require_actor(actor)
    if isinstance(crews_available, bool) or not 0 <= crews_available <= 100:
        raise ValidationError(
            f"crews available must be 0-100, not {crews_available}",
            code="sub_capacity_invalid",
        )
    with db.transaction() as conn:
        _subcontractor_row(conn, subcontractor_id)
        existing = fetch_one(
            conn,
            "SELECT * FROM subcontractor_capacity WHERE subcontractor_id = ? AND capacity_date = ?",
            (subcontractor_id, capacity_date.isoformat()),
        )
        if existing is None:
            cursor = conn.execute(
                "INSERT INTO subcontractor_capacity (subcontractor_id, capacity_date,"
                " crews_available, notes, recorded_by, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    subcontractor_id,
                    capacity_date.isoformat(),
                    crews_available,
                    optional_text(notes, field="notes"),
                    actor,
                    db.now_iso(),
                    db.now_iso(),
                ),
            )
            capacity_id = int(cursor.lastrowid or 0)
            previous = None
        else:
            capacity_id = int(existing["id"])
            previous = int(existing["crews_available"])
            conn.execute(
                "UPDATE subcontractor_capacity SET crews_available = ?, notes = ?,"
                " recorded_by = ?, updated_at = ? WHERE id = ?",
                (
                    crews_available,
                    optional_text(notes, field="notes"),
                    actor,
                    db.now_iso(),
                    capacity_id,
                ),
            )
        db.audit(
            conn,
            actor,
            "sub_capacity.set",
            "subcontractor_capacity",
            capacity_id,
            {
                "subcontractor_id": subcontractor_id,
                "capacity_date": capacity_date.isoformat(),
                "crews_available": crews_available,
                "previous_crews_available": previous,
            },
        )
        return require_row(
            conn,
            "SELECT c.*, s.name AS subcontractor_name FROM subcontractor_capacity c"
            " JOIN subcontractors s ON s.id = c.subcontractor_id WHERE c.id = ?",
            (capacity_id,),
            "capacity row missing",
            code="sub_capacity_not_found",
        )


def capacity_calendar(db: Database, *, date_from: date, date_to: date) -> Row:
    """Stated capacity beside issued work, per firm per date.

    Each issued or in-progress work order scheduled that date
    consumes one crew. Where no capacity was stated the row says
    so -- unstated is not zero, and not infinite either.
    """
    if date_to < date_from:
        raise ValidationError("date range ends before it starts", code="sub_capacity_range")
    if (date_to - date_from).days > 92:
        raise ValidationError("capacity calendar spans at most 93 days", code="sub_capacity_range")
    with db.read() as conn:
        capacity = fetch_all(
            conn,
            "SELECT c.*, s.name AS subcontractor_name FROM subcontractor_capacity c"
            " JOIN subcontractors s ON s.id = c.subcontractor_id"
            " WHERE c.capacity_date BETWEEN ? AND ?",
            (date_from.isoformat(), date_to.isoformat()),
        )
        work = fetch_all(
            conn,
            "SELECT w.subcontractor_id, s.name AS subcontractor_name,"
            " w.scheduled_date, COUNT(*) AS orders"
            " FROM subcontractor_work_orders w"
            " JOIN subcontractors s ON s.id = w.subcontractor_id"
            " WHERE w.scheduled_date BETWEEN ? AND ?"
            " AND w.status IN ('issued', 'in_progress')"
            " GROUP BY w.subcontractor_id, w.scheduled_date",
            (date_from.isoformat(), date_to.isoformat()),
        )
    rows: dict[tuple[int, str], Row] = {}
    for row in capacity:
        rows[(int(row["subcontractor_id"]), str(row["capacity_date"]))] = {
            "subcontractor_id": int(row["subcontractor_id"]),
            "subcontractor_name": row["subcontractor_name"],
            "date": row["capacity_date"],
            "crews_available": int(row["crews_available"]),
            "capacity_stated": True,
            "work_orders": 0,
        }
    for row in work:
        key = (int(row["subcontractor_id"]), str(row["scheduled_date"]))
        entry = rows.setdefault(
            key,
            {
                "subcontractor_id": int(row["subcontractor_id"]),
                "subcontractor_name": row["subcontractor_name"],
                "date": row["scheduled_date"],
                "crews_available": None,
                "capacity_stated": False,
                "work_orders": 0,
            },
        )
        entry["work_orders"] = int(row["orders"])
    calendar = sorted(rows.values(), key=lambda r: (str(r["date"]), str(r["subcontractor_name"])))
    for entry in calendar:
        entry["overcommitted"] = bool(
            entry["capacity_stated"] and int(entry["work_orders"]) > int(entry["crews_available"])
        )
        entry["headroom_crews"] = (
            int(entry["crews_available"]) - int(entry["work_orders"])
            if entry["capacity_stated"]
            else None
        )
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "days": (date_to - date_from).days + 1,
        "calendar": calendar,
        "overcommitted": sum(1 for entry in calendar if entry["overcommitted"]),
        "unstated_with_work": sum(
            1 for entry in calendar if not entry["capacity_stated"] and entry["work_orders"]
        ),
        "exit_code": 1 if any(entry["overcommitted"] for entry in calendar) else 0,
    }


def capacity_horizon(db: Database, *, as_of: date, days: int = 14) -> Row:
    """The calendar from a date, for reminders and the board."""
    if not 1 <= days <= 93:
        raise ValidationError("horizon must be 1-93 days", code="sub_capacity_range")
    return capacity_calendar(db, date_from=as_of, date_to=as_of + timedelta(days=days - 1))
