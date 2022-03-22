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

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_choice, require_positive_int, require_sku
from standfast.yards import check_location_capacity, list_locations, require_usable_location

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


def _source_location(conn: sqlite3.Connection, location_id: int) -> Row:
    """Fetch a location stock is leaving.

    A blocked location may be picked from or moved out of -- that is how
    it gets emptied for repair -- but a closed yard refuses everything.
    """
    row = fetch_one(
        conn,
        "SELECT l.*, y.name AS yard_name, y.status AS yard_status"
        " FROM yard_locations l JOIN yards y ON y.id = l.yard_id WHERE l.id = ?",
        (location_id,),
    )
    if row is None:
        raise NotFoundError(f"location {location_id} does not exist", code="location_not_found")
    if row["yard_status"] != "active":
        raise ConflictError(f"yard {row['yard_name']!r} is closed", code="yard_closed")
    return row


def _stored_at(conn: sqlite3.Connection, component_id: int, location_id: int, pool: str) -> int:
    row = fetch_one(
        conn,
        "SELECT quantity FROM component_locations"
        " WHERE component_id = ? AND location_id = ? AND condition_pool = ?",
        (component_id, location_id, pool),
    )
    return int(row["quantity"]) if row is not None else 0


def _decrement(
    conn: sqlite3.Connection,
    db: Database,
    *,
    component_id: int,
    location_id: int,
    pool: str,
    quantity: int,
    sku: str,
    location_code: str,
) -> None:
    stored = _stored_at(conn, component_id, location_id, pool)
    if quantity > stored:
        raise ConflictError(
            f"location {location_code} holds {stored} {pool} unit(s) of {sku}; "
            f"cannot take {quantity}",
            code="location_insufficient_stock",
        )
    if quantity == stored:
        conn.execute(
            "DELETE FROM component_locations"
            " WHERE component_id = ? AND location_id = ? AND condition_pool = ?",
            (component_id, location_id, pool),
        )
    else:
        conn.execute(
            "UPDATE component_locations SET quantity = quantity - ?, updated_at = ?"
            " WHERE component_id = ? AND location_id = ? AND condition_pool = ?",
            (quantity, db.now_iso(), component_id, location_id, pool),
        )


def pick(
    db: Database,
    *,
    actor: str,
    sku: str,
    location_id: int,
    quantity: int,
    pool: str = "serviceable",
) -> Row:
    """Take units off a shelf, e.g. to load a delivery.

    Picked units become unlocated: the pools still expect them in
    yards until the hire is dispatched or the stock is written off, so
    the reconciliation report shows them as unlocated in between.
    Picking more than the location holds is refused with the exact
    stored quantity.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_pool = require_choice(pool, CONDITION_POOLS, field="condition pool")
    require_positive_int(quantity, field="quantity")
    with db.transaction() as conn:
        component = _component(conn, clean_sku)
        location = _source_location(conn, location_id)
        _decrement(
            conn,
            db,
            component_id=int(component["id"]),
            location_id=location_id,
            pool=clean_pool,
            quantity=quantity,
            sku=clean_sku,
            location_code=str(location["code"]),
        )
        db.audit(
            conn,
            actor=actor,
            action="component_location.pick",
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


def move(
    db: Database,
    *,
    actor: str,
    sku: str,
    from_location_id: int,
    to_location_id: int,
    quantity: int,
    pool: str = "serviceable",
) -> Row:
    """Move units between locations, conserving the located total.

    The destination must be usable and have capacity; the source may
    be blocked (evacuation) but must hold the units. Moving within
    the same location is refused as meaningless.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_pool = require_choice(pool, CONDITION_POOLS, field="condition pool")
    require_positive_int(quantity, field="quantity")
    if from_location_id == to_location_id:
        raise ValidationError(
            "source and destination locations are the same",
            code="location_move_same",
        )
    with db.transaction() as conn:
        component = _component(conn, clean_sku)
        source = _source_location(conn, from_location_id)
        destination = require_usable_location(conn, to_location_id)
        check_location_capacity(destination, quantity)
        _decrement(
            conn,
            db,
            component_id=int(component["id"]),
            location_id=from_location_id,
            pool=clean_pool,
            quantity=quantity,
            sku=clean_sku,
            location_code=str(source["code"]),
        )
        conn.execute(
            "INSERT INTO component_locations (component_id, location_id, condition_pool,"
            " quantity, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (component_id, location_id, condition_pool) DO UPDATE SET"
            " quantity = quantity + excluded.quantity, updated_at = excluded.updated_at",
            (component["id"], to_location_id, clean_pool, quantity, db.now_iso()),
        )
        db.audit(
            conn,
            actor=actor,
            action="component_location.move",
            entity_type="component",
            entity_id=int(component["id"]),
            detail={
                "sku": clean_sku,
                "from_location_id": from_location_id,
                "from_code": source["code"],
                "to_location_id": to_location_id,
                "to_code": destination["code"],
                "pool": clean_pool,
                "quantity": quantity,
            },
        )
        return _movement_row(conn, component, to_location_id, clean_pool)


def reconciliation_report(
    db: Database, *, sku: str | None = None, discrepancies_only: bool = False
) -> list[Row]:
    """Compare located quantities with the reconciliation rule, per pool.

    Every component gets a serviceable and a damaged row. ``unlocated``
    units are expected in yards but not shelved anywhere (not yet put
    away, or picked for loading); a negative ``unlocated`` means more
    units are shelved than the pools expect in yards -- typically a
    hire dispatched without picking, a repair, or a write-off that
    bypassed locations. The report names the drift; it never adjusts
    either side to hide it.
    """
    clean_sku = require_sku(sku) if sku is not None else None
    with db.read() as conn:
        if clean_sku is not None:
            _component(conn, clean_sku)
        components = fetch_all_components(conn, clean_sku)
    rows: list[Row] = []
    for component in components:
        for pool in CONDITION_POOLS:
            if pool == "damaged":
                expected = int(component["stock_damaged"])
                located = int(component["located_damaged"])
            else:
                expected = (
                    int(component["stock_total"])
                    - int(component["stock_damaged"])
                    - int(component["stock_lost"])
                    - int(component["on_hire_outstanding"])
                )
                located = int(component["located_serviceable"])
            unlocated = expected - located
            if unlocated == 0:
                status = "reconciled"
            elif unlocated > 0:
                status = "unlocated"
            else:
                status = "over_located"
            if discrepancies_only and status == "reconciled":
                continue
            rows.append(
                {
                    "sku": component["sku"],
                    "component_name": component["name"],
                    "condition_pool": pool,
                    "expected_in_yards": expected,
                    "located": located,
                    "unlocated": unlocated,
                    "status": status,
                }
            )
    return rows


def fetch_all_components(conn: sqlite3.Connection, sku: str | None) -> list[Row]:
    """Components with located totals and on-hire outstanding, for reports."""
    return fetch_all(
        conn,
        "SELECT c.*, "
        " COALESCE((SELECT SUM(quantity) FROM component_locations cl"
        "   WHERE cl.component_id = c.id AND cl.condition_pool = 'serviceable'), 0)"
        "   AS located_serviceable,"
        " COALESCE((SELECT SUM(quantity) FROM component_locations cl"
        "   WHERE cl.component_id = c.id AND cl.condition_pool = 'damaged'), 0)"
        "   AS located_damaged,"
        " COALESCE((SELECT SUM(hl.quantity - hl.returned_quantity"
        "   - hl.damaged_quantity - hl.lost_quantity)"
        "   FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
        "   WHERE hl.component_id = c.id AND h.status = 'on_hire'), 0)"
        "   AS on_hire_outstanding"
        " FROM components c WHERE (? IS NULL OR c.sku = ?) ORDER BY c.sku",
        (sku, sku),
    )


def list_component_locations(
    db: Database, *, sku: str | None = None, location_id: int | None = None
) -> list[Row]:
    """Every shelved quantity, optionally for one component or location."""
    clean_sku = require_sku(sku) if sku is not None else None
    with db.read() as conn:
        if clean_sku is not None:
            _component(conn, clean_sku)
        if location_id is not None:
            _source_location(conn, location_id)
        return fetch_all(
            conn,
            "SELECT cl.*, c.sku, c.name AS component_name, l.code AS location_code,"
            " l.kind AS location_kind, l.yard_id, y.name AS yard_name"
            " FROM component_locations cl"
            " JOIN components c ON c.id = cl.component_id"
            " JOIN yard_locations l ON l.id = cl.location_id"
            " JOIN yards y ON y.id = l.yard_id"
            " WHERE cl.quantity > 0"
            " AND (? IS NULL OR c.sku = ?) AND (? IS NULL OR cl.location_id = ?)"
            " ORDER BY y.name, l.code, c.sku, cl.condition_pool",
            (clean_sku, clean_sku, location_id, location_id),
        )


def stock_by_location(db: Database, *, yard_id: int | None = None) -> list[Row]:
    """What sits where: every location with its shelved stock nested.

    Empty locations are included -- a bay with nothing in it is exactly
    what a put-away decision needs to see -- with capacity and the
    remaining room beside the stock lines.
    """
    locations = list_locations(db, yard_id=yard_id)
    shelved = list_component_locations(db)
    by_location: dict[int, list[Row]] = {}
    for row in shelved:
        by_location.setdefault(int(row["location_id"]), []).append(
            {
                "sku": row["sku"],
                "component_name": row["component_name"],
                "condition_pool": row["condition_pool"],
                "quantity": row["quantity"],
            }
        )
    for location in locations:
        location["stock"] = by_location.get(int(location["id"]), [])
    return locations


def pick_list(db: Database, *, hire_id: int) -> Row:
    """Where to pull a hire's components from, in deterministic order.

    For each hire line (SKU order) the serviceable locations holding
    that component are allocated greedily -- active locations first,
    then yard name, location code and id -- until the line quantity is
    covered or the shelves run out. A shortfall is reported per line,
    never hidden: located stock may be unlocated, out on another hire,
    or simply not put away yet. Locations are not reserved by a pick
    list; two pick lists can point at the same bay, and the pick
    itself is what takes units off the shelf.
    """
    with db.read() as conn:
        hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        if hire["status"] not in ("draft", "reserved"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; pick lists are for "
                "draft or reserved hires",
                code="pick_list_hire_state_invalid",
            )
        lines = fetch_all(
            conn,
            "SELECT hl.quantity, c.id AS component_id, c.sku, c.name AS component_name"
            " FROM hire_lines hl JOIN components c ON c.id = hl.component_id"
            " WHERE hl.hire_id = ? ORDER BY c.sku",
            (hire_id,),
        )
        result_lines: list[Row] = []
        total_shortfall = 0
        for line in lines:
            shelves = fetch_all(
                conn,
                "SELECT cl.location_id, cl.quantity, l.code AS location_code,"
                " l.status AS location_status, l.yard_id, y.name AS yard_name"
                " FROM component_locations cl"
                " JOIN yard_locations l ON l.id = cl.location_id"
                " JOIN yards y ON y.id = l.yard_id"
                " WHERE cl.component_id = ? AND cl.condition_pool = 'serviceable'"
                " AND cl.quantity > 0 AND y.status = 'active'"
                " AND l.status IN ('active', 'blocked')"
                " ORDER BY CASE l.status WHEN 'active' THEN 0 ELSE 1 END,"
                " y.name, l.code, l.id",
                (line["component_id"],),
            )
            required = int(line["quantity"])
            located_available = sum(int(shelf["quantity"]) for shelf in shelves)
            allocations: list[Row] = []
            remaining = required
            for shelf in shelves:
                if remaining == 0:
                    break
                take = min(remaining, int(shelf["quantity"]))
                allocations.append(
                    {
                        "location_id": shelf["location_id"],
                        "yard_id": shelf["yard_id"],
                        "yard_name": shelf["yard_name"],
                        "location_code": shelf["location_code"],
                        "location_status": shelf["location_status"],
                        "quantity": take,
                    }
                )
                remaining -= take
            total_shortfall += remaining
            result_lines.append(
                {
                    "sku": line["sku"],
                    "component_name": line["component_name"],
                    "quantity_required": required,
                    "located_available": located_available,
                    "allocated": required - remaining,
                    "shortfall": remaining,
                    "allocations": allocations,
                }
            )
    return {
        "hire_id": hire_id,
        "reference": hire["reference"],
        "hire_status": hire["status"],
        "lines": result_lines,
        "total_shortfall": total_shortfall,
    }
