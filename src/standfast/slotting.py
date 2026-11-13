"""Yard slotting: fast movers where the picking happens.

Pick frequency is measured from the audit trail -- every
``component_location.pick`` records the component, the location and
the quantity -- over a stated window ending on a stated date. For
the yard being slotted, a component's shortfall is exact: units
picked from that yard in the window minus serviceable units still
located there. Where a shortfall exists and another yard holds the
component, the plan suggests a transfer line from the remote
location holding the most, sized at the smallest of shortfall,
remote stock and the receiving location's stated headroom
(capacity 0 means no stated limit, as elsewhere). Velocity is the
component's share of the yard's picked quantity in basis points,
floored and stated.

A plan is a suggestion, never a stock move: applying it -- by
someone other than its creator -- creates draft transfer orders,
one per source yard, which still pass through dispatch checks.
Archiving a draft discards the suggestion; an applied plan is the
record of what was suggested and which transfers carry it.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import (
    Database,
    Row,
    fetch_all,
    filtered_rows,
    require_row,
    status_counts,
    transition_row,
)
from standfast.transfers import create_transfer
from standfast.validate import choice_or_none, optional_text, require_actor, require_positive_int
from standfast.yards import require_active_yard

SLOTTING_STATUSES = ("draft", "applied", "archived")

_SELECT = "SELECT p.*, y.name AS yard_name FROM slotting_plans p JOIN yards y ON y.id = p.yard_id"


def slotting_row(conn: sqlite3.Connection, plan_id: int) -> Row:
    return require_row(
        conn,
        _SELECT + " WHERE p.id = ?",
        (plan_id,),
        f"slotting plan {plan_id} does not exist",
        code="slotting_not_found",
    )


def _lines(conn: sqlite3.Connection, plan_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT l.*, c.sku, c.name AS component_name,"
        " fl.code AS from_location_code, fy.name AS from_yard_name,"
        " tl.code AS to_location_code"
        " FROM slotting_plan_lines l"
        " JOIN components c ON c.id = l.component_id"
        " JOIN yard_locations fl ON fl.id = l.from_location_id"
        " JOIN yards fy ON fy.id = fl.yard_id"
        " JOIN yard_locations tl ON tl.id = l.to_location_id"
        " WHERE l.slotting_plan_id = ? ORDER BY l.velocity_bp DESC, c.sku, l.id",
        (plan_id,),
    )


def _decorate(conn: sqlite3.Connection, row: Row) -> Row:
    row["lines"] = _lines(conn, int(row["id"]))
    row["line_count"] = len(row["lines"])
    row["total_quantity"] = sum(int(line["quantity"]) for line in row["lines"])
    return row


def pick_frequency(
    db: Database, *, yard_id: int, as_of: date | None = None, window_days: int = 90
) -> list[Row]:
    """Exact pick events and quantity per component at one yard."""
    require_positive_int(window_days, field="window days")
    end = as_of or date.today()
    start = end - timedelta(days=window_days - 1)
    with db.read() as conn:
        require_active_yard(conn, yard_id)
        rows = fetch_all(
            conn,
            "SELECT a.entity_id AS component_id, c.sku,"
            " COUNT(*) AS pick_events,"
            " COALESCE(SUM(CAST(json_extract(a.detail, '$.quantity') AS INTEGER)), 0)"
            "   AS pick_quantity"
            " FROM audit_log a"
            " JOIN components c ON c.id = a.entity_id"
            " JOIN yard_locations l"
            "   ON l.id = CAST(json_extract(a.detail, '$.location_id') AS INTEGER)"
            " WHERE a.action = 'component_location.pick'"
            " AND l.yard_id = ?"
            " AND date(a.created_at) BETWEEN ? AND ?"
            " GROUP BY a.entity_id, c.sku"
            " ORDER BY pick_quantity DESC, c.sku",
            (yard_id, start.isoformat(), end.isoformat()),
        )
    total = sum(int(row["pick_quantity"]) for row in rows)
    for row in rows:
        row["velocity_bp"] = int(row["pick_quantity"]) * 10000 // total if total else None
        row["window_start"] = start.isoformat()
        row["window_end"] = end.isoformat()
    return rows


def create_slotting_plan(
    db: Database,
    *,
    actor: str,
    yard_id: int,
    as_of: date | None = None,
    window_days: int = 90,
    notes: str | None = None,
) -> Row:
    """Suggest transfers covering exact pick shortfalls at a yard."""
    actor = require_actor(actor)
    require_positive_int(window_days, field="window days")
    if window_days > 730:
        raise ValidationError("window days must be at most 730", code="slotting_window_too_long")
    end = as_of or date.today()
    frequency = pick_frequency(db, yard_id=yard_id, as_of=end, window_days=window_days)
    with db.transaction() as conn:
        yard = require_active_yard(conn, yard_id)
        targets = fetch_all(
            conn,
            "SELECT l.*, COALESCE(SUM(cl.quantity), 0) AS located"
            " FROM yard_locations l"
            " LEFT JOIN component_locations cl ON cl.location_id = l.id"
            " WHERE l.yard_id = ? AND l.status = 'active'"
            " AND l.kind IN ('bay', 'rack')"
            " GROUP BY l.id ORDER BY l.code, l.id",
            (yard_id,),
        )
        if not targets:
            raise StateError(
                f"yard {yard['name']!r} has no active bay or rack to slot into",
                code="slotting_no_target_location",
            )
        headroom: dict[int, int | None] = {
            int(t["id"]): (
                None
                if int(t["capacity_units"]) == 0
                else int(t["capacity_units"]) - int(t["located"])
            )
            for t in targets
        }
        cursor = conn.execute(
            "INSERT INTO slotting_plans (reference, yard_id, window_days, as_of,"
            " created_by, created_at, notes) VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (
                yard_id,
                window_days,
                end.isoformat(),
                actor,
                db.now_iso(),
                optional_text(notes, field="notes"),
            ),
        )
        plan_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "slotting_plans", plan_id, "SLOT")
        suggested = 0
        for freq in frequency:
            component_id = int(freq["component_id"])
            local = fetch_all(
                conn,
                "SELECT COALESCE(SUM(cl.quantity), 0) AS n"
                " FROM component_locations cl"
                " JOIN yard_locations l ON l.id = cl.location_id"
                " WHERE cl.component_id = ? AND l.yard_id = ?"
                " AND cl.condition_pool = 'serviceable'",
                (component_id, yard_id),
            )[0]["n"]
            shortfall = int(freq["pick_quantity"]) - int(local)
            if shortfall <= 0:
                continue
            remote = fetch_all(
                conn,
                "SELECT cl.location_id, cl.quantity, l.yard_id"
                " FROM component_locations cl"
                " JOIN yard_locations l ON l.id = cl.location_id"
                " JOIN yards y ON y.id = l.yard_id"
                " WHERE cl.component_id = ? AND l.yard_id != ?"
                " AND cl.condition_pool = 'serviceable' AND cl.quantity > 0"
                " AND l.status = 'active' AND y.status = 'active'"
                " ORDER BY cl.quantity DESC, cl.location_id",
                (component_id, yard_id),
            )
            for source in remote:
                if shortfall <= 0:
                    break
                target = next(
                    (
                        t
                        for t in targets
                        if headroom[int(t["id"])] is None or int(headroom[int(t["id"])]) > 0  # type: ignore[arg-type]
                    ),
                    None,
                )
                if target is None:
                    break
                room = headroom[int(target["id"])]
                quantity = min(shortfall, int(source["quantity"]))
                if room is not None:
                    quantity = min(quantity, room)
                    headroom[int(target["id"])] = room - quantity
                if quantity <= 0:
                    continue
                conn.execute(
                    "INSERT INTO slotting_plan_lines (slotting_plan_id,"
                    " component_id, from_location_id, to_location_id, quantity,"
                    " pick_events, pick_quantity, velocity_bp)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        plan_id,
                        component_id,
                        int(source["location_id"]),
                        int(target["id"]),
                        quantity,
                        int(freq["pick_events"]),
                        int(freq["pick_quantity"]),
                        freq["velocity_bp"],
                    ),
                )
                shortfall -= quantity
                suggested += 1
        db.audit(
            conn,
            actor,
            "slotting.plan",
            "slotting_plan",
            plan_id,
            {"reference": reference, "yard": yard["name"], "lines": suggested},
        )
        return _decorate(conn, slotting_row(conn, plan_id))


def get_slotting_plan(db: Database, plan_id: int) -> Row:
    with db.read() as conn:
        return _decorate(conn, slotting_row(conn, plan_id))


def list_slotting_plans(
    db: Database, *, status: str | None = None, yard_id: int | None = None
) -> list[Row]:
    rows = filtered_rows(
        db,
        _SELECT,
        filters={
            "p.status = ?": choice_or_none(status, SLOTTING_STATUSES, field="slotting status"),
            "p.yard_id = ?": yard_id,
        },
        suffix=" ORDER BY p.id DESC",
    )
    with db.read() as conn:
        return [_decorate(conn, row) for row in rows]


def apply_slotting_plan(
    db: Database, *, actor: str, plan_id: int, applied_on: date | None = None
) -> Row:
    """Segregated apply: one draft transfer per source yard, exactly once."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        plan = slotting_row(conn, plan_id)
        if plan["status"] != "draft":
            raise StateError(
                f"slotting plan {plan['reference']} is {plan['status']}; "
                "only a draft can be applied",
                code="slotting_transition_invalid",
            )
        if actor == plan["created_by"]:
            raise ValidationError(
                "the plan creator cannot apply their own slotting plan",
                code="slotting_apply_segregated",
            )
        lines = _lines(conn, plan_id)
        if not lines:
            raise StateError(
                f"slotting plan {plan['reference']} suggests nothing; "
                "archive it instead of applying an empty plan",
                code="slotting_plan_empty",
            )
        by_source: dict[int, list[Row]] = {}
        for line in lines:
            source_yard = fetch_all(
                conn,
                "SELECT yard_id FROM yard_locations WHERE id = ?",
                (int(line["from_location_id"]),),
            )[0]["yard_id"]
            by_source.setdefault(int(source_yard), []).append(line)
        transfers: list[int] = []
        for source_yard_id, group in sorted(by_source.items()):
            order = create_transfer(
                db,
                actor=actor,
                from_yard_id=source_yard_id,
                to_yard_id=int(plan["yard_id"]),
                lines=[
                    (
                        str(line["sku"]),
                        int(line["from_location_id"]),
                        int(line["quantity"]),
                        "serviceable",
                    )
                    for line in group
                ],
                notes=f"slotting plan {plan['reference']}",
            )
            transfers.append(int(order["id"]))
            for line in group:
                conn.execute(
                    "UPDATE slotting_plan_lines SET transfer_order_id = ? WHERE id = ?",
                    (int(order["id"]), int(line["id"])),
                )
        conn.execute(
            "UPDATE slotting_plans SET status = 'applied', applied_by = ?,"
            " applied_on = ? WHERE id = ?",
            (actor, (applied_on or date.today()).isoformat(), plan_id),
        )
        db.audit(
            conn,
            actor,
            "slotting.apply",
            "slotting_plan",
            plan_id,
            {"reference": plan["reference"], "transfer_order_ids": transfers},
        )
        row = _decorate(conn, slotting_row(conn, plan_id))
        row["transfer_order_ids"] = transfers
        return row


def archive_slotting_plan(db: Database, *, actor: str, plan_id: int) -> Row:
    transition_row(
        db,
        actor,
        "slotting_plans",
        plan_id,
        slotting_row,
        ("draft",),
        {"status": "archived"},
        action="slotting.archive",
        entity_type="slotting_plan",
        code="slotting_transition_invalid",
        label="slotting plan",
        tail=" and cannot be archived",
    )
    return get_slotting_plan(db, plan_id)


def slotting_summary(db: Database, *, as_of: date | None = None) -> Row:
    when = as_of or date.today()
    with db.read() as conn:
        counts = status_counts(conn, "slotting_plans", SLOTTING_STATUSES)
        draft_lines = fetch_all(
            conn,
            "SELECT COUNT(*) AS n, COALESCE(SUM(l.quantity), 0) AS units"
            " FROM slotting_plan_lines l"
            " JOIN slotting_plans p ON p.id = l.slotting_plan_id"
            " WHERE p.status = 'draft'",
        )[0]
    return {
        "as_of": when.isoformat(),
        "plans": counts,
        "draft_lines": int(draft_lines["n"]),
        "draft_units": int(draft_lines["units"]),
    }
