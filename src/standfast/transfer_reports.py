"""Transfer ageing, yard stock summary and hire fulfilment planning."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.transfers import create_transfer
from standfast.validate import require_actor
from standfast.yard_stock import allocate_serviceable


def transfer_ageing(db: Database, *, as_of: date) -> list[Row]:
    """Dispatched/part-received orders with stock still in transit.

    Age is whole days since dispatch; buckets are current (0-1 days),
    2-3, 4-7 and over 7 -- a transfer older than a week is a phone
    call, not a statistic.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT o.id AS order_id, o.reference, o.status, o.dispatched_at,"
            " fy.name AS from_yard_name, ty.name AS to_yard_name,"
            " SUM(l.quantity - l.received_quantity - l.variance_quantity)"
            "  AS in_transit_units,"
            " SUM((l.quantity - l.received_quantity - l.variance_quantity)"
            "     * c.replacement_cost_cents) AS in_transit_value_cents"
            " FROM transfer_orders o"
            " JOIN yards fy ON fy.id = o.from_yard_id"
            " JOIN yards ty ON ty.id = o.to_yard_id"
            " JOIN transfer_order_lines l ON l.transfer_order_id = o.id"
            " JOIN components c ON c.id = l.component_id"
            " WHERE o.status IN ('dispatched', 'part_received')"
            " GROUP BY o.id ORDER BY o.dispatched_at, o.id",
        )
    result: list[Row] = []
    for row in rows:
        dispatched = date.fromisoformat(str(row["dispatched_at"])[:10])
        age = (as_of - dispatched).days
        bucket = (
            "current"
            if age <= 1
            else "2-3 days"
            if age <= 3
            else "4-7 days"
            if age <= 7
            else "over 7 days"
        )
        result.append(
            {
                **row,
                "in_transit_units": int(row["in_transit_units"]),
                "in_transit_value_cents": int(row["in_transit_value_cents"]),
                "age_days": age,
                "bucket": bucket,
            }
        )
    return result


def yard_stock_summary(db: Database) -> list[Row]:
    """Per yard: shelved units and value by pool, plus transit in/out."""
    with db.read() as conn:
        yards = fetch_all(conn, "SELECT id, name, status FROM yards ORDER BY name")
        shelved = fetch_all(
            conn,
            "SELECT l.yard_id, cl.condition_pool, SUM(cl.quantity) AS units,"
            " SUM(cl.quantity * c.replacement_cost_cents) AS value_cents"
            " FROM component_locations cl"
            " JOIN yard_locations l ON l.id = cl.location_id"
            " JOIN components c ON c.id = cl.component_id"
            " GROUP BY l.yard_id, cl.condition_pool",
        )
        transit = fetch_all(
            conn,
            "SELECT o.from_yard_id, o.to_yard_id,"
            " SUM(l.quantity - l.received_quantity - l.variance_quantity) AS units"
            " FROM transfer_orders o"
            " JOIN transfer_order_lines l ON l.transfer_order_id = o.id"
            " WHERE o.status IN ('dispatched', 'part_received')"
            " GROUP BY o.from_yard_id, o.to_yard_id",
        )
        locations = fetch_all(
            conn,
            "SELECT yard_id, COUNT(*) AS n FROM yard_locations GROUP BY yard_id",
        )
    by_yard: dict[int, Row] = {}
    for yard in yards:
        by_yard[int(yard["id"])] = {
            "yard_id": yard["id"],
            "yard_name": yard["name"],
            "status": yard["status"],
            "location_count": 0,
            "serviceable_units": 0,
            "serviceable_value_cents": 0,
            "damaged_units": 0,
            "damaged_value_cents": 0,
            "in_transit_in_units": 0,
            "in_transit_out_units": 0,
        }
    for row in locations:
        if int(row["yard_id"]) in by_yard:
            by_yard[int(row["yard_id"])]["location_count"] = int(row["n"])
    for row in shelved:
        entry = by_yard.get(int(row["yard_id"]))
        if entry is None:
            continue
        pool = str(row["condition_pool"])
        entry[f"{pool}_units"] = int(row["units"])
        entry[f"{pool}_value_cents"] = int(row["value_cents"])
    for row in transit:
        units = int(row["units"])
        if int(row["from_yard_id"]) in by_yard:
            by_yard[int(row["from_yard_id"])]["in_transit_out_units"] += units
        if int(row["to_yard_id"]) in by_yard:
            by_yard[int(row["to_yard_id"])]["in_transit_in_units"] += units
    return [by_yard[int(yard["id"])] for yard in yards]


def hire_fulfilment_plan(db: Database, *, hire_id: int) -> Row:
    """How a draft/reserved hire would be fulfilled across yards.

    Greedy shelf allocation per line (the shared allocator), grouped
    by yard, with the yards a transfer would need to come from when
    more than one yard must contribute, and exact shortfalls. A plan
    reserves nothing.
    """
    with db.read() as conn:
        hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        if hire["status"] not in ("draft", "reserved"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; fulfilment plans"
                " are for draft or reserved hires",
                code="fulfilment_hire_state_invalid",
            )
        lines = fetch_all(
            conn,
            "SELECT hl.quantity, c.id AS component_id, c.sku,"
            " c.name AS component_name FROM hire_lines hl"
            " JOIN components c ON c.id = hl.component_id"
            " WHERE hl.hire_id = ? ORDER BY c.sku",
            (hire_id,),
        )
        plan_lines: list[Row] = []
        yard_units: dict[str, int] = defaultdict(int)
        total_shortfall = 0
        for line in lines:
            required = int(line["quantity"])
            allocations, shortfall = allocate_serviceable(conn, int(line["component_id"]), required)
            for allocation in allocations:
                yard_units[str(allocation["yard_name"])] += int(allocation["quantity"])
            total_shortfall += shortfall
            plan_lines.append(
                {
                    "sku": line["sku"],
                    "component_name": line["component_name"],
                    "quantity_required": required,
                    "allocated": required - shortfall,
                    "shortfall": shortfall,
                    "allocations": allocations,
                    "yards_involved": sorted({str(a["yard_name"]) for a in allocations}),
                }
            )
    yards_involved = sorted(yard_units)
    return {
        "hire_id": hire_id,
        "reference": hire["reference"],
        "hire_status": hire["status"],
        "lines": plan_lines,
        "total_shortfall": total_shortfall,
        "yards_involved": yards_involved,
        "units_by_yard": dict(sorted(yard_units.items())),
        "needs_transfer": len(yards_involved) > 1,
        "fulfillable": total_shortfall == 0,
    }


def create_fulfilment_transfers(db: Database, *, actor: str, hire_id: int, to_yard_id: int) -> Row:
    """Turn a fulfilment plan into draft transfer orders to one yard.

    Allocations already shelved at ``to_yard_id`` stay put; every
    other yard's allocations become one draft order per source yard.
    A plan with a shortfall is refused whole -- creating partial
    transfers would strand stock for a hire that cannot be fulfilled.
    Drafts reserve nothing; dispatch remains the stock check.
    """
    actor = require_actor(actor)
    plan = hire_fulfilment_plan(db, hire_id=hire_id)
    if not plan["fulfillable"]:
        short = ", ".join(
            f"{line['sku']} short {line['shortfall']}"
            for line in plan["lines"]
            if line["shortfall"]
        )
        raise ConflictError(
            f"hire {plan['reference']} cannot be fulfilled: {short}",
            code="fulfilment_shortfall",
        )
    by_source: dict[int, list[tuple[str, int, int, str]]] = defaultdict(list)
    already_local = 0
    for line in plan["lines"]:
        for allocation in line["allocations"]:
            if int(allocation["yard_id"]) == to_yard_id:
                already_local += int(allocation["quantity"])
            else:
                by_source[int(allocation["yard_id"])].append(
                    (
                        str(line["sku"]),
                        int(allocation["location_id"]),
                        int(allocation["quantity"]),
                        "serviceable",
                    )
                )
    orders: list[Row] = []
    with db.transaction():
        for from_yard_id in sorted(by_source):
            orders.append(
                create_transfer(
                    db,
                    actor=actor,
                    from_yard_id=from_yard_id,
                    to_yard_id=to_yard_id,
                    lines=by_source[from_yard_id],
                    notes=f"fulfilment for hire {plan['reference']}",
                )
            )
    return {
        "hire_id": hire_id,
        "reference": plan["reference"],
        "to_yard_id": to_yard_id,
        "already_local_units": already_local,
        "transfer_orders": orders,
    }
