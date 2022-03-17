"""Component quantities by yard location, with quantity conservation.

Stock pools on the component record (owned, damaged, lost, committed)
remain the system of record for *how many* units exist; locations say
*where* the units that are physically in a yard sit. The two views are
tied together by one explicit reconciliation rule, per component:

* serviceable units expected in yards =
  ``stock_total - stock_damaged - stock_lost - on-hire outstanding``.
  Reserved units are still physically in the yard, so they count;
  units out on hire do not.
* damaged units expected in yards = ``stock_damaged``.
* lost units are never located.

Located quantities may lag the expectation (stock not yet put away is
reported as *unlocated*), but they may never exceed it: put-away that
would locate more units than the rule expects in yards is refused with
the exact numbers. Picks and moves conserve the located total. When
other operations move the pools -- a hire dispatched without picking,
a repair, a write-off -- the located total can drift from expectation;
:func:`reconciliation_report` surfaces that drift instead of hiding it.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError
from standfast.store import Database, Row, fetch_one
from standfast.validate import require_actor, require_choice, require_positive_int, require_sku
from standfast.yards import check_location_capacity, require_usable_location

CONDITION_POOLS = ("serviceable", "damaged")


def _component(conn: sqlite3.Connection, sku: str) -> Row:
    row = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (sku,))
    if row is None:
        raise NotFoundError(f"component {sku} does not exist", code="component_not_found")
    return row


def on_hire_outstanding(conn: sqlite3.Connection, component_id: int) -> int:
    """Units of a component physically out on hire right now."""
    row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(hl.quantity - hl.returned_quantity"
        " - hl.damaged_quantity - hl.lost_quantity), 0) AS outstanding"
        " FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
        " WHERE hl.component_id = ? AND h.status = 'on_hire'",
        (component_id,),
    )
    return int(row["outstanding"]) if row is not None else 0


def expected_in_yards(conn: sqlite3.Connection, component: Row, pool: str) -> int:
    """Units of one condition pool the reconciliation rule expects in yards."""
    if pool == "damaged":
        return int(component["stock_damaged"])
    return (
        int(component["stock_total"])
        - int(component["stock_damaged"])
        - int(component["stock_lost"])
        - on_hire_outstanding(conn, int(component["id"]))
    )


def located_quantity(conn: sqlite3.Connection, component_id: int, pool: str) -> int:
    row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(quantity), 0) AS located FROM component_locations"
        " WHERE component_id = ? AND condition_pool = ?",
        (component_id, pool),
    )
    return int(row["located"]) if row is not None else 0


def _movement_row(conn: sqlite3.Connection, component: Row, location_id: int, pool: str) -> Row:
    row = fetch_one(
        conn,
        "SELECT cl.*, c.sku, l.code AS location_code, l.yard_id,"
        " y.name AS yard_name"
        " FROM component_locations cl"
        " JOIN components c ON c.id = cl.component_id"
        " JOIN yard_locations l ON l.id = cl.location_id"
        " JOIN yards y ON y.id = l.yard_id"
        " WHERE cl.component_id = ? AND cl.location_id = ? AND cl.condition_pool = ?",
        (component["id"], location_id, pool),
    )
    if row is None:  # quantity reached zero and the row was removed
        location = fetch_one(
            conn,
            "SELECT l.code, l.yard_id, y.name AS yard_name FROM yard_locations l"
            " JOIN yards y ON y.id = l.yard_id WHERE l.id = ?",
            (location_id,),
        )
        assert location is not None
        row = {
            "component_id": component["id"],
            "location_id": location_id,
            "condition_pool": pool,
            "quantity": 0,
            "sku": component["sku"],
            "location_code": location["code"],
            "yard_id": location["yard_id"],
            "yard_name": location["yard_name"],
        }
    expected = expected_in_yards(conn, component, pool)
    located = located_quantity(conn, int(component["id"]), pool)
    row["expected_in_yards"] = expected
    row["located_total"] = located
    row["unlocated"] = expected - located
    return row


def put_away(
    db: Database,
    *,
    actor: str,
    sku: str,
    location_id: int,
    quantity: int,
    pool: str = "serviceable",
) -> Row:
    """Locate units at a bay or rack after receipt, return or repair.

    Refused when the location is unusable, when it would overfill the
    location's capacity, or when it would locate more units than the
    reconciliation rule expects in yards -- you cannot shelve boards
    the pools say are out on hire, damaged or lost.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_pool = require_choice(pool, CONDITION_POOLS, field="condition pool")
    require_positive_int(quantity, field="quantity")
    with db.transaction() as conn:
        component = _component(conn, clean_sku)
        location = require_usable_location(conn, location_id)
        check_location_capacity(location, quantity)
        expected = expected_in_yards(conn, component, clean_pool)
        located = located_quantity(conn, int(component["id"]), clean_pool)
        if located + quantity > expected:
            raise ConflictError(
                f"putting away {quantity} {clean_pool} unit(s) of {clean_sku} would "
                f"locate {located + quantity}, but only {expected} are expected in "
                f"yards ({expected - located} unlocated)",
                code="location_exceeds_stock",
            )
        conn.execute(
            "INSERT INTO component_locations (component_id, location_id, condition_pool,"
            " quantity, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (component_id, location_id, condition_pool) DO UPDATE SET"
            " quantity = quantity + excluded.quantity, updated_at = excluded.updated_at",
            (component["id"], location_id, clean_pool, quantity, db.now_iso()),
        )
        db.audit(
            conn,
            actor=actor,
            action="component_location.put_away",
            entity_type="component",
            entity_id=int(component["id"]),
            detail={
                "sku": clean_sku,
                "location_id": location_id,
                "location_code": location["code"],
                "pool": clean_pool,
                "quantity": quantity,
            },
        )
        return _movement_row(conn, component, location_id, clean_pool)
