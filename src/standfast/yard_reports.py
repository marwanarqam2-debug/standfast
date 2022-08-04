"""Read-only yard reports: reconciliation, stock by location, pick lists.

Split from :mod:`standfast.yard_stock` at the read/write seam: that
module moves units under quantity conservation, this one reports where
units sit and where the located totals drift from the stock pools.
Nothing here writes.
"""

from __future__ import annotations

import sqlite3

from standfast.components import component_row
from standfast.errors import NotFoundError, StateError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_sku
from standfast.yard_stock import CONDITION_POOLS, _source_location
from standfast.yards import list_locations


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
            component_row(conn, clean_sku)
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
            component_row(conn, clean_sku)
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
