"""Yard capacity planning: will the stock fit, and where should it move?

A plan snapshots every active location in every active yard:
stated capacity (0 = no stated limit, utilisation ``None`` --
never a fake percentage), units actually located there in both
condition pools, and a projection applying the plan's stated
growth assumption exactly::

    projected = ceil(current * (10000 + growth_bp) / 10000)

Overflow is ``max(0, projected - capacity)`` for capped
locations. Rebalancing suggestions move serviceable units from
projected-overflow locations to locations in other yards with
projected headroom, largest overflow first, deterministic by
location id; applying a plan creates one draft transfer order
per (origin yard, destination yard) pair exactly once. Draft
transfers reserve nothing -- dispatch still checks the stock.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.transfers import create_transfer
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

PLAN_STATUSES = ("draft", "applied", "archived")

_PLAN_SELECT = "SELECT * FROM capacity_plans"
_LINE_SELECT = (
    "SELECT l.*, y.name AS yard_name, loc.code AS location_code,"
    " loc.kind AS location_kind"
    " FROM capacity_plan_lines l"
    " JOIN yards y ON y.id = l.yard_id"
    " JOIN yard_locations loc ON loc.id = l.location_id"
)


def projected_units(current: int, growth_bp: int) -> int:
    """Exact ceiling projection; growth may be negative (shrinkage)."""
    numerator = current * (10_000 + growth_bp)
    return -(-numerator // 10_000)


def utilisation_bp(projected: int, capacity: int) -> int | None:
    """Floor basis points of capacity; ``None`` when uncapped."""
    if capacity == 0:
        return None
    # Floors, unlike rates: utilisation never claims full early.
    return projected * 10_000 // capacity


def _plan_row(conn: sqlite3.Connection, plan_id: int) -> Row:
    plan = require_row(
        conn,
        _PLAN_SELECT + " WHERE id = ?",
        (plan_id,),
        f"capacity plan {plan_id} does not exist",
        code="capacity_plan_not_found",
    )
    plan["lines"] = fetch_all(
        conn,
        _LINE_SELECT + " WHERE l.plan_id = ? ORDER BY l.overflow_units DESC, l.location_id",
        (plan_id,),
    )
    plan["total_capacity_units"] = sum(
        int(line["capacity_units"]) for line in plan["lines"] if int(line["capacity_units"]) > 0
    )
    plan["total_current_units"] = sum(int(line["current_units"]) for line in plan["lines"])
    plan["total_projected_units"] = sum(int(line["projected_units"]) for line in plan["lines"])
    plan["total_overflow_units"] = sum(int(line["overflow_units"]) for line in plan["lines"])
    plan["uncapped_locations"] = sum(
        1 for line in plan["lines"] if int(line["capacity_units"]) == 0
    )
    return plan


def create_plan(
    db: Database,
    *,
    actor: str,
    name: str,
    as_of: date,
    horizon_weeks: int = 12,
    growth_bp: int = 0,
    notes: str | None = None,
) -> Row:
    """Snapshot locations and project stock by the stated growth."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="plan name")
    if not 1 <= horizon_weeks <= 104:
        raise ValidationError(
            f"horizon {horizon_weeks} weeks is outside 1..104",
            code="capacity_horizon_invalid",
        )
    if not -9_000 <= growth_bp <= 100_000:
        raise ValidationError(
            f"growth {growth_bp}bp is outside -9000..100000",
            code="capacity_growth_invalid",
        )
    with db.transaction() as conn:
        locations = fetch_all(
            conn,
            "SELECT loc.id, loc.yard_id, loc.capacity_units,"
            " COALESCE(SUM(cl.quantity), 0) AS current_units"
            " FROM yard_locations loc"
            " JOIN yards y ON y.id = loc.yard_id"
            " LEFT JOIN component_locations cl ON cl.location_id = loc.id"
            " WHERE loc.status = 'active' AND y.status = 'active'"
            " GROUP BY loc.id ORDER BY loc.yard_id, loc.id",
        )
        if not locations:
            raise ConflictError(
                "no active yard locations to plan capacity for",
                code="capacity_no_locations",
            )
        cursor = conn.execute(
            "INSERT INTO capacity_plans (reference, name, as_of, horizon_weeks,"
            " growth_bp, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                as_of.isoformat(),
                horizon_weeks,
                growth_bp,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        plan_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "capacity_plans", plan_id, "CAP")
        for location in locations:
            capacity = int(location["capacity_units"])
            current = int(location["current_units"])
            projected = projected_units(current, growth_bp)
            overflow = max(0, projected - capacity) if capacity else 0
            conn.execute(
                "INSERT INTO capacity_plan_lines (plan_id, yard_id, location_id,"
                " capacity_units, current_units, projected_units, overflow_units,"
                " utilisation_bp) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    plan_id,
                    int(location["yard_id"]),
                    int(location["id"]),
                    capacity,
                    current,
                    projected,
                    overflow,
                    utilisation_bp(projected, capacity),
                ),
            )
        db.audit(
            conn,
            actor,
            "capacity.plan_create",
            "capacity_plan",
            plan_id,
            {"reference": reference, "growth_bp": growth_bp, "locations": len(locations)},
        )
        return _plan_row(conn, plan_id)


def get_plan(db: Database, plan_id: int) -> Row:
    with db.read() as conn:
        return _plan_row(conn, plan_id)


def list_plans(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, PLAN_STATUSES, field="plan status")
    return filtered_rows(
        db,
        "SELECT p.*, COUNT(l.id) AS line_count,"
        " COALESCE(SUM(l.overflow_units), 0) AS total_overflow_units"
        " FROM capacity_plans p LEFT JOIN capacity_plan_lines l ON l.plan_id = p.id",
        filters={"p.status = ?": status},
        suffix=" GROUP BY p.id ORDER BY p.id DESC",
    )


def archive_plan(db: Database, *, actor: str, plan_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        plan = _plan_row(conn, plan_id)
        require_status(
            plan,
            ("draft",),
            f"plan {plan['reference']} is {plan['status']}; only draft plans archive",
            code="capacity_plan_transition_invalid",
        )
        conn.execute("UPDATE capacity_plans SET status = 'archived' WHERE id = ?", (plan_id,))
        db.audit(conn, actor, "capacity.plan_archive", "capacity_plan", plan_id)
        return _plan_row(conn, plan_id)


def overflow_report(db: Database, plan_id: int) -> Row:
    """Projected overflow by yard, worst location first."""
    with db.read() as conn:
        plan = _plan_row(conn, plan_id)
    by_yard: dict[int, Row] = {}
    for line in plan["lines"]:
        yard = by_yard.setdefault(
            int(line["yard_id"]),
            {
                "yard_id": int(line["yard_id"]),
                "yard_name": line["yard_name"],
                "capacity_units": 0,
                "current_units": 0,
                "projected_units": 0,
                "overflow_units": 0,
                "locations": 0,
            },
        )
        yard["capacity_units"] += int(line["capacity_units"])
        yard["current_units"] += int(line["current_units"])
        yard["projected_units"] += int(line["projected_units"])
        yard["overflow_units"] += int(line["overflow_units"])
        yard["locations"] += 1
    yards = sorted(by_yard.values(), key=lambda row: (-int(row["overflow_units"]), row["yard_id"]))
    for yard in yards:
        yard["utilisation_bp"] = utilisation_bp(
            int(yard["projected_units"]), int(yard["capacity_units"])
        )
    return {
        "plan_id": plan_id,
        "reference": plan["reference"],
        "as_of": plan["as_of"],
        "horizon_weeks": plan["horizon_weeks"],
        "growth_bp": plan["growth_bp"],
        "total_overflow_units": plan["total_overflow_units"],
        "yards": yards,
        "overflow_lines": [line for line in plan["lines"] if int(line["overflow_units"]) > 0],
    }


def rebalance_suggestions(db: Database, plan_id: int) -> list[Row]:
    """Serviceable moves relieving projected overflow, exact units.

    Sources are overflow locations (largest first); destinations
    are capped locations in other yards with projected headroom
    (largest headroom first). Quantities never exceed the
    serviceable units actually located at the source, the source
    overflow, or the destination headroom. Uncapped destinations
    are not suggested: headroom there is unstated, not infinite.
    """
    with db.read() as conn:
        plan = _plan_row(conn, plan_id)
        stock = fetch_all(
            conn,
            "SELECT cl.location_id, cl.quantity, c.sku"
            " FROM component_locations cl JOIN components c ON c.id = cl.component_id"
            " WHERE cl.condition_pool = 'serviceable' AND cl.quantity > 0"
            " ORDER BY cl.location_id, c.sku",
        )
    by_location: dict[int, list[Row]] = {}
    for row in stock:
        by_location.setdefault(int(row["location_id"]), []).append(
            {"sku": row["sku"], "quantity": int(row["quantity"])}
        )
    destinations = [
        {
            "yard_id": int(line["yard_id"]),
            "yard_name": line["yard_name"],
            "location_id": int(line["location_id"]),
            "location_code": line["location_code"],
            "headroom": int(line["capacity_units"]) - int(line["projected_units"]),
        }
        for line in plan["lines"]
        if int(line["capacity_units"]) > 0
        and int(line["projected_units"]) < int(line["capacity_units"])
    ]
    destinations.sort(key=lambda row: (-int(row["headroom"]), int(row["location_id"])))
    suggestions: list[Row] = []
    for line in plan["lines"]:
        remaining = int(line["overflow_units"])
        if remaining <= 0:
            continue
        for item in by_location.get(int(line["location_id"]), []):
            while remaining > 0 and int(item["quantity"]) > 0:
                target = next(
                    (
                        dest
                        for dest in destinations
                        if int(dest["headroom"]) > 0
                        and int(dest["yard_id"]) != int(line["yard_id"])
                    ),
                    None,
                )
                if target is None:
                    break
                quantity = min(remaining, int(item["quantity"]), int(target["headroom"]))
                suggestions.append(
                    {
                        "sku": item["sku"],
                        "quantity": quantity,
                        "from_yard_id": int(line["yard_id"]),
                        "from_yard_name": line["yard_name"],
                        "source_location_id": int(line["location_id"]),
                        "source_location_code": line["location_code"],
                        "to_yard_id": int(target["yard_id"]),
                        "to_yard_name": target["yard_name"],
                        "destination_location_id": int(target["location_id"]),
                        "destination_location_code": target["location_code"],
                        "condition_pool": "serviceable",
                    }
                )
                remaining -= quantity
                item["quantity"] = int(item["quantity"]) - quantity
                target["headroom"] = int(target["headroom"]) - quantity
            if remaining <= 0:
                break
    return suggestions


def apply_rebalance(db: Database, *, actor: str, plan_id: int) -> Row:
    """Create draft transfers from suggestions, exactly once."""
    actor = require_actor(actor)
    suggestions = rebalance_suggestions(db, plan_id)
    with db.transaction() as conn:
        plan = _plan_row(conn, plan_id)
        require_status(
            plan,
            ("draft",),
            f"plan {plan['reference']} is {plan['status']}; only draft plans apply",
            code="capacity_plan_transition_invalid",
        )
        grouped: dict[tuple[int, int], list[tuple[str, int, int, str]]] = {}
        for suggestion in suggestions:
            key = (int(suggestion["from_yard_id"]), int(suggestion["to_yard_id"]))
            grouped.setdefault(key, []).append(
                (
                    str(suggestion["sku"]),
                    int(suggestion["source_location_id"]),
                    int(suggestion["quantity"]),
                    "serviceable",
                )
            )
        transfers = []
        for (from_yard, to_yard), lines in sorted(grouped.items()):
            transfer = create_transfer(
                db,
                actor=actor,
                from_yard_id=from_yard,
                to_yard_id=to_yard,
                lines=lines,
                notes=f"Capacity plan {plan['reference']} rebalancing",
            )
            transfers.append(
                {
                    "id": transfer["id"],
                    "reference": transfer["reference"],
                    "from_yard_id": from_yard,
                    "to_yard_id": to_yard,
                    "total_quantity": transfer["total_quantity"],
                }
            )
        conn.execute(
            "UPDATE capacity_plans SET status = 'applied', applied_by = ?,"
            " applied_at = ? WHERE id = ?",
            (actor, db.now_iso(), plan_id),
        )
        db.audit(
            conn,
            actor,
            "capacity.plan_apply",
            "capacity_plan",
            plan_id,
            {"transfers": len(transfers), "suggestions": len(suggestions)},
        )
        applied = _plan_row(conn, plan_id)
        applied["transfers"] = transfers
        applied["suggestions_applied"] = len(suggestions)
        return applied


def compare_plans(db: Database, plan_id: int, other_plan_id: int) -> Row:
    """Line-by-line difference between two plans, by location.

    Locations present in only one plan are reported as added or
    removed rather than silently dropped; deltas are
    ``other - plan`` so a later plan reads as movement.
    """
    with db.read() as conn:
        plan = _plan_row(conn, plan_id)
        other = _plan_row(conn, other_plan_id)
    mine = {int(line["location_id"]): line for line in plan["lines"]}
    theirs = {int(line["location_id"]): line for line in other["lines"]}
    rows: list[Row] = []
    for location_id in sorted(set(mine) | set(theirs)):
        before = mine.get(location_id)
        after = theirs.get(location_id)
        reference = after or before
        assert reference is not None
        rows.append(
            {
                "location_id": location_id,
                "yard_name": reference["yard_name"],
                "location_code": reference["location_code"],
                "change": ("added" if before is None else "removed" if after is None else "kept"),
                "capacity_delta": int(after["capacity_units"]) - int(before["capacity_units"])
                if before and after
                else None,
                "current_delta": int(after["current_units"]) - int(before["current_units"])
                if before and after
                else None,
                "projected_delta": int(after["projected_units"]) - int(before["projected_units"])
                if before and after
                else None,
                "overflow_delta": int(after["overflow_units"]) - int(before["overflow_units"])
                if before and after
                else None,
            }
        )
    return {
        "plan_reference": plan["reference"],
        "other_reference": other["reference"],
        "total_overflow_delta": int(other["total_overflow_units"])
        - int(plan["total_overflow_units"]),
        "total_projected_delta": int(other["total_projected_units"])
        - int(plan["total_projected_units"]),
        "lines": rows,
    }
