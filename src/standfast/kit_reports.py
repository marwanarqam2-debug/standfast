"""Kit availability and pick lists: the scarcest ingredient decides."""

from __future__ import annotations

import sqlite3

from standfast.kits import kit_items, kit_row
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_positive_int


def _availability_rows(conn: sqlite3.Connection, kit_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT ki.quantity AS quantity_per_kit, c.sku, c.name AS component_name,"
        " ca.available, ca.owned_available, ca.cross_hired, ca.committed"
        " FROM kit_items ki"
        " JOIN components c ON c.id = ki.component_id"
        " JOIN component_availability ca ON ca.id = ki.component_id"
        " WHERE ki.kit_id = ? ORDER BY c.sku",
        (kit_id,),
    )


def kit_availability(db: Database, kit_id: int) -> Row:
    """Whole kits buildable from current availability, limiters named."""
    with db.read() as conn:
        kit = kit_row(conn, kit_id)
        rows = _availability_rows(conn, kit_id)
    for row in rows:
        row["kits_supported"] = int(row["available"]) // int(row["quantity_per_kit"])
    available_kits = min((int(row["kits_supported"]) for row in rows), default=0)
    return {
        "kit_id": kit_id,
        "code": kit["code"],
        "status": kit["status"],
        "available_kits": available_kits,
        "limiting_skus": [
            row["sku"] for row in rows if int(row["kits_supported"]) == available_kits
        ],
        "items": rows,
    }


def kit_pick_list(db: Database, kit_id: int, *, kit_quantity: int) -> Row:
    """What to pick for ``kit_quantity`` kits, shortfalls explicit.

    Located quantities come from yard locations (serviceable pool);
    unlocated stock is reported separately so a pick list never
    promises units nobody can find.
    """
    require_positive_int(kit_quantity, field="kit quantity")
    with db.read() as conn:
        kit = kit_row(conn, kit_id)
        rows = _availability_rows(conn, kit_id)
        located = {
            int(row["component_id"]): int(row["located"])
            for row in fetch_all(
                conn,
                "SELECT cl.component_id, COALESCE(SUM(cl.quantity), 0) AS located"
                " FROM component_locations cl"
                " JOIN kit_items ki ON ki.component_id = cl.component_id"
                " WHERE ki.kit_id = ? AND cl.condition_pool = 'serviceable'"
                " GROUP BY cl.component_id",
                (kit_id,),
            )
        }
        component_ids = {
            str(item["sku"]): int(item["component_id"]) for item in kit_items(conn, kit_id)
        }
    items = []
    for row in rows:
        required = int(row["quantity_per_kit"]) * kit_quantity
        available = int(row["available"])
        items.append(
            {
                "sku": row["sku"],
                "component_name": row["component_name"],
                "quantity_per_kit": int(row["quantity_per_kit"]),
                "required": required,
                "available": available,
                "located_serviceable": located.get(component_ids[str(row["sku"])], 0),
                "shortfall": max(required - available, 0),
            }
        )
    return {
        "kit_id": kit_id,
        "code": kit["code"],
        "kit_quantity": kit_quantity,
        "fulfillable": all(item["shortfall"] == 0 for item in items),
        "items": items,
    }


def kit_availability_by_yard(db: Database, kit_id: int) -> list[Row]:
    """Whole kits buildable per yard from located serviceable stock.

    A kit that is available in aggregate may still need a transfer:
    this shows where complete kits can actually be picked today.
    """
    with db.read() as conn:
        kit_row(conn, kit_id)
        rows = fetch_all(
            conn,
            "SELECT y.id AS yard_id, y.name AS yard_name, c.sku,"
            " ki.quantity AS quantity_per_kit,"
            " COALESCE(SUM(cl.quantity), 0) AS located_serviceable"
            " FROM kits k"
            " JOIN kit_items ki ON ki.kit_id = k.id"
            " JOIN components c ON c.id = ki.component_id"
            " CROSS JOIN yards y"
            " LEFT JOIN yard_locations yl ON yl.yard_id = y.id"
            " LEFT JOIN component_locations cl"
            "   ON cl.location_id = yl.id AND cl.component_id = c.id"
            "  AND cl.condition_pool = 'serviceable'"
            " WHERE k.id = ? AND y.status = 'active'"
            " GROUP BY y.id, c.id ORDER BY y.name, c.sku",
            (kit_id,),
        )
    yards: dict[int, Row] = {}
    for row in rows:
        yard = yards.setdefault(
            int(row["yard_id"]),
            {"yard_id": row["yard_id"], "yard_name": row["yard_name"], "items": []},
        )
        row["kits_supported"] = int(row["located_serviceable"]) // int(row["quantity_per_kit"])
        yard["items"].append(row)
    result = []
    for yard in yards.values():
        items = yard["items"]
        available = min((int(item["kits_supported"]) for item in items), default=0)
        yard["available_kits"] = available
        yard["limiting_skus"] = [
            item["sku"] for item in items if int(item["kits_supported"]) == available
        ]
        result.append(yard)
    result.sort(key=lambda yard: (-int(yard["available_kits"]), str(yard["yard_name"])))
    return result
