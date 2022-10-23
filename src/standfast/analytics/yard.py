"""Yard analytics: reconciliation, stock by location, pick lists.

Rewritten when reporting consolidated into :mod:`standfast.analytics`:
reconciliation is one UNION over the two condition pools, and the
pick list fetches every shelf for the hire in a single query instead
of one query per line. Nothing here writes; the report names drift
between located quantities and stock pools, never adjusts either
side to hide it.
"""

from __future__ import annotations

from collections import defaultdict

from standfast.components import component_row
from standfast.errors import NotFoundError, StateError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_sku
from standfast.yard_stock import _source_location
from standfast.yards import list_locations


def reconciliation_report(
    db: Database, *, sku: str | None = None, discrepancies_only: bool = False
) -> list[Row]:
    """Compare located quantities with the reconciliation rule, per pool.

    ``unlocated`` units are expected in yards but not shelved; a
    negative value (``over_located``) means more is shelved than the
    pools expect -- typically a dispatch without picking, a repair,
    or a write-off that bypassed locations.
    """
    clean_sku = require_sku(sku) if sku is not None else None
    with db.read() as conn:
        if clean_sku is not None:
            component_row(conn, clean_sku)
        rows = fetch_all(
            conn,
            "WITH transit AS ("
            " SELECT l.component_id, l.condition_pool,"
            "  SUM(l.quantity - l.received_quantity - l.variance_quantity) AS qty"
            " FROM transfer_order_lines l"
            " JOIN transfer_orders o ON o.id = l.transfer_order_id"
            " WHERE o.status IN ('dispatched', 'part_received')"
            " GROUP BY l.component_id, l.condition_pool),"
            " pools AS ("
            " SELECT c.sku, c.name AS component_name, 'serviceable' AS condition_pool,"
            "  c.stock_total - c.stock_damaged - c.stock_lost - COALESCE(("
            "   SELECT SUM(hl.quantity - hl.returned_quantity - hl.damaged_quantity"
            "     - hl.lost_quantity) FROM hire_lines hl"
            "   JOIN hires h ON h.id = hl.hire_id"
            "   WHERE hl.component_id = c.id AND h.status = 'on_hire'), 0)"
            "  - COALESCE((SELECT qty FROM transit t WHERE t.component_id = c.id"
            "     AND t.condition_pool = 'serviceable'), 0)"
            "   AS expected_in_yards,"
            "  COALESCE((SELECT qty FROM transit t WHERE t.component_id = c.id"
            "     AND t.condition_pool = 'serviceable'), 0) AS in_transit,"
            "  COALESCE((SELECT SUM(quantity) FROM component_locations cl"
            "   WHERE cl.component_id = c.id AND cl.condition_pool = 'serviceable'), 0)"
            "   AS located"
            " FROM components c WHERE (? IS NULL OR c.sku = ?)"
            " UNION ALL"
            " SELECT c.sku, c.name, 'damaged',"
            "  c.stock_damaged - COALESCE((SELECT qty FROM transit t"
            "   WHERE t.component_id = c.id AND t.condition_pool = 'damaged'), 0),"
            "  COALESCE((SELECT qty FROM transit t WHERE t.component_id = c.id"
            "   AND t.condition_pool = 'damaged'), 0),"
            "  COALESCE((SELECT SUM(quantity) FROM component_locations cl"
            "   WHERE cl.component_id = c.id AND cl.condition_pool = 'damaged'), 0)"
            " FROM components c WHERE (? IS NULL OR c.sku = ?))"
            " SELECT *, expected_in_yards - located AS unlocated,"
            " CASE WHEN expected_in_yards = located THEN 'reconciled'"
            "   WHEN expected_in_yards > located THEN 'unlocated'"
            "   ELSE 'over_located' END AS status"
            " FROM pools WHERE (NOT ? OR expected_in_yards != located)"
            " ORDER BY sku, CASE condition_pool WHEN 'serviceable' THEN 0 ELSE 1 END",
            (clean_sku, clean_sku, clean_sku, clean_sku, int(discrepancies_only)),
        )
    for row in rows:
        for key in ("expected_in_yards", "in_transit", "located", "unlocated"):
            row[key] = int(row[key])
    return rows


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

    Empty locations are included -- a bay with nothing in it is
    exactly what a put-away decision needs to see.
    """
    locations = list_locations(db, yard_id=yard_id)
    by_location: dict[int, list[Row]] = defaultdict(list)
    for row in list_component_locations(db):
        by_location[int(row["location_id"])].append(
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

    Each line (SKU order) allocates greedily from serviceable shelves
    -- active locations first, then yard name, location code, id --
    until covered or the shelves run out. Shortfalls are reported
    per line, never hidden. A pick list reserves nothing; the pick
    itself takes units off the shelf.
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
        shelves = fetch_all(
            conn,
            "SELECT cl.component_id, cl.location_id, cl.quantity,"
            " l.code AS location_code, l.status AS location_status,"
            " l.yard_id, y.name AS yard_name"
            " FROM component_locations cl"
            " JOIN yard_locations l ON l.id = cl.location_id"
            " JOIN yards y ON y.id = l.yard_id"
            " WHERE cl.condition_pool = 'serviceable' AND cl.quantity > 0"
            " AND y.status = 'active' AND l.status IN ('active', 'blocked')"
            " AND cl.component_id IN (SELECT component_id FROM hire_lines"
            "   WHERE hire_id = ?)"
            " ORDER BY cl.component_id,"
            " CASE l.status WHEN 'active' THEN 0 ELSE 1 END, y.name, l.code, l.id",
            (hire_id,),
        )
    shelves_by_component: dict[int, list[Row]] = defaultdict(list)
    for shelf in shelves:
        shelves_by_component[int(shelf["component_id"])].append(shelf)
    result_lines: list[Row] = []
    total_shortfall = 0
    for line in lines:
        required = int(line["quantity"])
        component_shelves = shelves_by_component.get(int(line["component_id"]), [])
        allocations: list[Row] = []
        remaining = required
        for shelf in component_shelves:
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
                "located_available": sum(int(s["quantity"]) for s in component_shelves),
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
