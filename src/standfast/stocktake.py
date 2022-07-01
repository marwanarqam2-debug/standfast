"""Stocktakes: count what is in the yard against what the system says.

A stocktake snapshots the located quantities in its scope -- one
location, one yard, or every yard -- as ``expected_quantity`` per
location, component and condition pool. Counters record what they
actually find; a blind count hides the expectation on the count sheet
so counters count the shelf, not the paperwork. Submission flags
large variances for a recount by a second counter; approval (in
:mod:`standfast.stocktake_approval`) applies the counted quantities
to the location records and the stock pools atomically, and the
approver is never one of the counters.

While a stocktake is open, counting or in review, no second stocktake
may cover any of the same locations: two snapshots of one shelf would
adjust it twice.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_sku,
)
from standfast.yard_stock import CONDITION_POOLS

STOCKTAKE_STATUSES = ("open", "counting", "review", "approved", "cancelled")
LIVE_STATUSES = ("open", "counting", "review")


def stocktake_row(conn: sqlite3.Connection, stocktake_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT s.*, y.name AS yard_name, l.code AS location_code,"
        " COUNT(sl.id) AS line_count,"
        " COALESCE(SUM(CASE WHEN sl.counted_quantity IS NOT NULL THEN 1 ELSE 0 END), 0)"
        "   AS counted_lines,"
        " COALESCE(SUM(sl.recount_required), 0) AS recount_lines"
        " FROM stocktakes s"
        " LEFT JOIN yards y ON y.id = s.yard_id"
        " LEFT JOIN yard_locations l ON l.id = s.location_id"
        " LEFT JOIN stocktake_lines sl ON sl.stocktake_id = s.id"
        " WHERE s.id = ? GROUP BY s.id",
        (stocktake_id,),
    )
    if row is None:
        raise NotFoundError(f"stocktake {stocktake_id} does not exist", code="stocktake_not_found")
    row["blind_count"] = bool(row["blind_count"])
    return row


def stocktake_line_rows(conn: sqlite3.Connection, stocktake_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT sl.*, c.sku, c.name AS component_name, l.code AS location_code,"
        " COALESCE(sl.recount_quantity, sl.counted_quantity) AS final_quantity,"
        " CASE WHEN sl.counted_quantity IS NULL THEN NULL"
        "      ELSE COALESCE(sl.recount_quantity, sl.counted_quantity)"
        "           - sl.expected_quantity END AS final_variance,"
        " l.yard_id, y.name AS yard_name"
        " FROM stocktake_lines sl"
        " JOIN components c ON c.id = sl.component_id"
        " JOIN yard_locations l ON l.id = sl.location_id"
        " JOIN yards y ON y.id = l.yard_id"
        " WHERE sl.stocktake_id = ?"
        " ORDER BY y.name, l.code, c.sku, sl.condition_pool",
        (stocktake_id,),
    )


def _scope_locations(
    conn: sqlite3.Connection, *, yard_id: int | None, location_id: int | None
) -> tuple[int | None, list[Row]]:
    """Resolve the scope to (yard_id, locations), validating as we go."""
    if location_id is not None:
        location = fetch_one(
            conn,
            "SELECT l.*, y.name AS yard_name, y.status AS yard_status"
            " FROM yard_locations l JOIN yards y ON y.id = l.yard_id WHERE l.id = ?",
            (location_id,),
        )
        if location is None:
            raise NotFoundError(f"location {location_id} does not exist", code="location_not_found")
        if yard_id is not None and int(location["yard_id"]) != yard_id:
            raise ValidationError(
                f"location {location_id} is not in yard {yard_id}",
                code="stocktake_scope_mismatch",
            )
        if location["yard_status"] != "active":
            raise ConflictError(f"yard {location['yard_name']!r} is closed", code="yard_closed")
        if location["status"] == "closed":
            raise ConflictError(f"location {location['code']} is closed", code="location_closed")
        return int(location["yard_id"]), [location]
    if yard_id is not None:
        yard = fetch_one(conn, "SELECT * FROM yards WHERE id = ?", (yard_id,))
        if yard is None:
            raise NotFoundError(f"yard {yard_id} does not exist", code="yard_not_found")
        if yard["status"] != "active":
            raise ConflictError(f"yard {yard['name']!r} is closed", code="yard_closed")
        locations = fetch_all(
            conn,
            "SELECT * FROM yard_locations WHERE yard_id = ? AND status != 'closed' ORDER BY code",
            (yard_id,),
        )
        return yard_id, locations
    locations = fetch_all(
        conn,
        "SELECT l.* FROM yard_locations l JOIN yards y ON y.id = l.yard_id"
        " WHERE y.status = 'active' AND l.status != 'closed' ORDER BY y.name, l.code",
    )
    return None, locations


def create_stocktake(
    db: Database,
    *,
    actor: str,
    yard_id: int | None = None,
    location_id: int | None = None,
    blind_count: bool = False,
    recount_threshold_units: int = 10,
    recount_threshold_value_cents: int = 0,
    notes: str | None = None,
) -> Row:
    """Open a stocktake, snapshotting expected quantities in scope.

    Scope is one location, one whole yard, or -- with neither given --
    every active yard. A variance whose absolute units reach
    ``recount_threshold_units`` (or whose value at replacement cost
    reaches ``recount_threshold_value_cents``, when that is non-zero)
    will need a recount before the stocktake can be approved; a units
    threshold of 0 flags every non-zero variance.
    """
    actor = require_actor(actor)
    require_non_negative_int(recount_threshold_units, field="recount threshold units")
    require_non_negative_cents(recount_threshold_value_cents, field="recount threshold value")
    with db.transaction() as conn:
        scope_yard_id, locations = _scope_locations(conn, yard_id=yard_id, location_id=location_id)
        if not locations:
            raise ValidationError(
                "stocktake scope contains no locations to count",
                code="stocktake_scope_empty",
            )
        location_ids = [int(location["id"]) for location in locations]
        placeholders = ", ".join("?" for _ in location_ids)
        overlap = fetch_one(
            conn,
            "SELECT s.reference FROM stocktakes s"  # noqa: S608 - bound ids
            " JOIN stocktake_lines sl ON sl.stocktake_id = s.id"
            f" WHERE s.status IN ('open', 'counting', 'review')"
            f" AND sl.location_id IN ({placeholders}) LIMIT 1",
            location_ids,
        )
        if overlap is None:
            # A live stocktake with no lines yet still owns its scope.
            overlap = fetch_one(
                conn,
                "SELECT reference FROM stocktakes WHERE status IN ('open', 'counting', 'review')"
                " AND ((? IS NOT NULL AND location_id = ?)"
                "      OR (? IS NOT NULL AND yard_id = ? AND location_id IS NULL)"
                "      OR (yard_id IS NULL AND location_id IS NULL)) LIMIT 1",
                (location_id, location_id, scope_yard_id, scope_yard_id),
            )
        if overlap is not None:
            raise ConflictError(
                f"stocktake {overlap['reference']} already covers part of this scope",
                code="stocktake_overlap",
            )
        cursor = conn.execute(
            "INSERT INTO stocktakes (reference, yard_id, location_id, blind_count,"
            " recount_threshold_units, recount_threshold_value_cents, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scope_yard_id,
                location_id,
                int(blind_count),
                recount_threshold_units,
                recount_threshold_value_cents,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        stocktake_id = int(cursor.lastrowid or 0)
        reference = f"ST-{stocktake_id:06d}"
        conn.execute("UPDATE stocktakes SET reference = ? WHERE id = ?", (reference, stocktake_id))
        conn.execute(
            "INSERT INTO stocktake_lines (stocktake_id, location_id, component_id,"  # noqa: S608
            " condition_pool, expected_quantity, replacement_cost_cents,"
            " created_at, updated_at)"
            " SELECT ?, cl.location_id, cl.component_id, cl.condition_pool,"
            " cl.quantity, c.replacement_cost_cents, ?, ?"
            " FROM component_locations cl"
            " JOIN components c ON c.id = cl.component_id"
            f" WHERE cl.location_id IN ({placeholders})",
            (stocktake_id, db.now_iso(), db.now_iso(), *location_ids),
        )
        row = stocktake_row(conn, stocktake_id)
        db.audit(
            conn,
            actor=actor,
            action="stocktake.create",
            entity_type="stocktake",
            entity_id=stocktake_id,
            detail={
                "reference": reference,
                "yard_id": scope_yard_id,
                "location_id": location_id,
                "blind_count": blind_count,
                "line_count": row["line_count"],
            },
        )
        return row


def get_stocktake(db: Database, stocktake_id: int) -> Row:
    """One stocktake with its lines and variances."""
    with db.read() as conn:
        row = stocktake_row(conn, stocktake_id)
        row["lines"] = stocktake_line_rows(conn, stocktake_id)
        return row


def list_stocktakes(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, STOCKTAKE_STATUSES, field="stocktake status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.*, y.name AS yard_name, l.code AS location_code,"
            " COUNT(sl.id) AS line_count,"
            " COALESCE(SUM(CASE WHEN sl.counted_quantity IS NOT NULL THEN 1 ELSE 0 END), 0)"
            "   AS counted_lines"
            " FROM stocktakes s"
            " LEFT JOIN yards y ON y.id = s.yard_id"
            " LEFT JOIN yard_locations l ON l.id = s.location_id"
            " LEFT JOIN stocktake_lines sl ON sl.stocktake_id = s.id"
            " WHERE (? IS NULL OR s.status = ?) GROUP BY s.id ORDER BY s.id",
            (status, status),
        )
    for row in rows:
        row["blind_count"] = bool(row["blind_count"])
    return rows


def count_sheet(db: Database, stocktake_id: int) -> Row:
    """The sheet counters work from.

    On a blind count still in progress the expected quantity and
    variance are withheld -- counters count the shelf, not the
    paperwork. Once the stocktake reaches review the expectation is
    revealed, because review is exactly where variances are judged.
    """
    with db.read() as conn:
        row = stocktake_row(conn, stocktake_id)
        lines = stocktake_line_rows(conn, stocktake_id)
    blind = bool(row["blind_count"]) and row["status"] in LIVE_STATUSES[:2]
    sheet_lines: list[Row] = []
    for line in lines:
        entry: Row = {
            "line_id": line["id"],
            "location_id": line["location_id"],
            "location_code": line["location_code"],
            "yard_name": line["yard_name"],
            "sku": line["sku"],
            "component_name": line["component_name"],
            "condition_pool": line["condition_pool"],
            "counted_quantity": line["counted_quantity"],
            "counted_by": line["counted_by"],
            "recount_required": bool(line["recount_required"]),
            "recount_quantity": line["recount_quantity"],
        }
        if not blind:
            entry["expected_quantity"] = line["expected_quantity"]
            entry["variance_quantity"] = line["variance_quantity"]
        sheet_lines.append(entry)
    return {
        "stocktake_id": row["id"],
        "reference": row["reference"],
        "status": row["status"],
        "blind_count": bool(row["blind_count"]),
        "expected_hidden": blind,
        "lines": sheet_lines,
    }


def record_count(
    db: Database,
    *,
    actor: str,
    stocktake_id: int,
    sku: str,
    location_id: int,
    quantity: int,
    pool: str = "serviceable",
) -> Row:
    """Record one counted quantity; the actor is the counter.

    Counting a component the snapshot does not expect at that
    location adds a line with expected zero -- found stock is a
    variance like any other, not an error. The location must be in
    the stocktake's scope. Re-counting a line before submission
    replaces the count and its counter. The first count moves the
    stocktake from open to counting.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_pool = require_choice(pool, CONDITION_POOLS, field="condition pool")
    require_non_negative_int(quantity, field="counted quantity")
    with db.transaction() as conn:
        stocktake = stocktake_row(conn, stocktake_id)
        if stocktake["status"] not in ("open", "counting"):
            raise StateError(
                f"stocktake {stocktake['reference']} is {stocktake['status']} and takes no counts",
                code="stocktake_not_counting",
            )
        _require_location_in_scope(conn, stocktake, location_id)
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        line = fetch_one(
            conn,
            "SELECT * FROM stocktake_lines WHERE stocktake_id = ? AND location_id = ?"
            " AND component_id = ? AND condition_pool = ?",
            (stocktake_id, location_id, component["id"], clean_pool),
        )
        if line is None:
            cursor = conn.execute(
                "INSERT INTO stocktake_lines (stocktake_id, location_id, component_id,"
                " condition_pool, expected_quantity, counted_quantity,"
                " replacement_cost_cents, counted_by, counted_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
                (
                    stocktake_id,
                    location_id,
                    component["id"],
                    clean_pool,
                    quantity,
                    component["replacement_cost_cents"],
                    actor,
                    db.now_iso(),
                    db.now_iso(),
                    db.now_iso(),
                ),
            )
            line_id = int(cursor.lastrowid or 0)
        else:
            line_id = int(line["id"])
            conn.execute(
                "UPDATE stocktake_lines SET counted_quantity = ?, counted_by = ?,"
                " counted_at = ?, recount_required = 0, recount_quantity = NULL,"
                " recount_by = NULL, recount_at = NULL, updated_at = ? WHERE id = ?",
                (quantity, actor, db.now_iso(), db.now_iso(), line_id),
            )
        if stocktake["status"] == "open":
            conn.execute("UPDATE stocktakes SET status = 'counting' WHERE id = ?", (stocktake_id,))
        db.audit(
            conn,
            actor=actor,
            action="stocktake.count",
            entity_type="stocktake",
            entity_id=stocktake_id,
            detail={
                "reference": stocktake["reference"],
                "sku": clean_sku,
                "location_id": location_id,
                "pool": clean_pool,
                "counted_quantity": quantity,
            },
        )
        result = _line_result(conn, stocktake, line_id)
        return result


def _require_location_in_scope(conn: sqlite3.Connection, stocktake: Row, location_id: int) -> Row:
    location = fetch_one(
        conn,
        "SELECT l.*, y.status AS yard_status FROM yard_locations l"
        " JOIN yards y ON y.id = l.yard_id WHERE l.id = ?",
        (location_id,),
    )
    if location is None:
        raise NotFoundError(f"location {location_id} does not exist", code="location_not_found")
    if stocktake["location_id"] is not None and int(stocktake["location_id"]) != location_id:
        raise ValidationError(
            f"location {location_id} is outside stocktake {stocktake['reference']}'s scope",
            code="stocktake_location_out_of_scope",
        )
    if stocktake["yard_id"] is not None and int(location["yard_id"]) != int(stocktake["yard_id"]):
        raise ValidationError(
            f"location {location_id} is outside stocktake {stocktake['reference']}'s yard",
            code="stocktake_location_out_of_scope",
        )
    if location["yard_status"] != "active" or location["status"] == "closed":
        raise ConflictError(f"location {location['code']} is closed", code="location_closed")
    return location


def _line_result(conn: sqlite3.Connection, stocktake: Row, line_id: int) -> Row:
    line = fetch_one(
        conn,
        "SELECT sl.*, c.sku, l.code AS location_code FROM stocktake_lines sl"
        " JOIN components c ON c.id = sl.component_id"
        " JOIN yard_locations l ON l.id = sl.location_id WHERE sl.id = ?",
        (line_id,),
    )
    assert line is not None
    result: Row = {
        "stocktake_id": stocktake["id"],
        "reference": stocktake["reference"],
        "line_id": line["id"],
        "sku": line["sku"],
        "location_id": line["location_id"],
        "location_code": line["location_code"],
        "condition_pool": line["condition_pool"],
        "counted_quantity": line["counted_quantity"],
        "counted_by": line["counted_by"],
    }
    # A blind counter is not told the variance they just created.
    if not stocktake["blind_count"]:
        result["expected_quantity"] = line["expected_quantity"]
        result["variance_quantity"] = line["variance_quantity"]
    return result
