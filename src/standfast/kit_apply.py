"""Applying kits to hires and quotes, and checking kit returns.

Explosion goes through the ordinary line-adding services with the
kit-discounted rate as the explicit rate, inside one transaction:
either every ingredient lands or none does. The discount applies to
the rate resolution would otherwise give (contract card, customer
list, standard, customer and duration discounts first), rounded
half-up per unit per week, and is snapshotted on the application row
so later kit edits never reprice a hire already made.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.billing import chargeable_weeks
from standfast.contracts import contract_price_list_id
from standfast.errors import ConflictError, NotFoundError, StateError
from standfast.hires import _hire_row, _lines, add_line, get_hire
from standfast.kits import kit_items, require_active_kit
from standfast.pricing import apply_discount_bp
from standfast.pricing_resolve import resolve_rate
from standfast.quotes import _quote_row, add_quote_line, load_quote
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_positive_int


def _discounted_rate(
    conn: sqlite3.Connection,
    *,
    customer_id: int,
    component_id: int,
    on_date: date,
    weeks: int,
    contract_id: int | None,
    discount_bp: int,
) -> int:
    component = fetch_one(conn, "SELECT * FROM components WHERE id = ?", (component_id,))
    assert component is not None
    pricing = resolve_rate(
        conn,
        customer_id=customer_id,
        component=component,
        on_date=on_date,
        weeks=weeks,
        price_list_id_override=contract_price_list_id(conn, contract_id),
    )
    return apply_discount_bp(int(pricing["weekly_rate_cents"]), discount_bp)


def apply_kit_to_hire(
    db: Database, *, actor: str, hire_id: int, kit_id: int, kit_quantity: int
) -> Row:
    """Explode ``kit_quantity`` kits onto a draft/reserved hire."""
    actor = require_actor(actor)
    require_positive_int(kit_quantity, field="kit quantity")
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        kit = require_active_kit(conn, kit_id)
        items = kit_items(conn, kit_id)
        start = date.fromisoformat(str(hire["start_date"]))
        weeks = chargeable_weeks(start, date.fromisoformat(str(hire["expected_end_date"])))
        for item in items:
            rate = _discounted_rate(
                conn,
                customer_id=int(hire["customer_id"]),
                component_id=int(item["component_id"]),
                on_date=start,
                weeks=weeks,
                contract_id=hire["contract_id"],
                discount_bp=int(kit["discount_bp"]),
            )
            add_line(
                db,
                actor=actor,
                hire_id=hire_id,
                sku=str(item["sku"]),
                quantity=int(item["quantity"]) * kit_quantity,
                weekly_rate_cents=rate,
            )
        cursor = conn.execute(
            "INSERT INTO hire_kit_applications"
            " (hire_id, kit_id, kit_quantity, discount_bp, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (hire_id, kit_id, kit_quantity, kit["discount_bp"], actor, db.now_iso()),
        )
        db.audit(
            conn,
            actor=actor,
            action="kit.apply_hire",
            entity_type="hire",
            entity_id=hire_id,
            detail={
                "kit_code": kit["code"],
                "kit_quantity": kit_quantity,
                "discount_bp": kit["discount_bp"],
                "application_id": int(cursor.lastrowid or 0),
            },
        )
    result = get_hire(db, hire_id)
    with db.read() as conn:
        result["kit_applications"] = hire_kit_applications(conn, hire_id)
    return result


def apply_kit_to_quote(
    db: Database, *, actor: str, quote_id: int, kit_id: int, kit_quantity: int
) -> Row:
    """Explode ``kit_quantity`` kits onto a draft quote."""
    actor = require_actor(actor)
    require_positive_int(kit_quantity, field="kit quantity")
    with db.transaction() as conn:
        quote = _quote_row(conn, quote_id)
        kit = require_active_kit(conn, kit_id)
        items = kit_items(conn, kit_id)
        start = date.fromisoformat(str(quote["hire_start_date"]))
        for item in items:
            rate = _discounted_rate(
                conn,
                customer_id=int(quote["customer_id"]),
                component_id=int(item["component_id"]),
                on_date=start,
                weeks=int(quote["hire_weeks"]),
                contract_id=quote["contract_id"],
                discount_bp=int(kit["discount_bp"]),
            )
            add_quote_line(
                db,
                actor=actor,
                quote_id=quote_id,
                sku=str(item["sku"]),
                quantity=int(item["quantity"]) * kit_quantity,
                weekly_rate_cents=rate,
            )
        cursor = conn.execute(
            "INSERT INTO quote_kit_applications"
            " (quote_id, kit_id, kit_quantity, discount_bp, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (quote_id, kit_id, kit_quantity, kit["discount_bp"], actor, db.now_iso()),
        )
        db.audit(
            conn,
            actor=actor,
            action="kit.apply_quote",
            entity_type="quote",
            entity_id=quote_id,
            detail={
                "kit_code": kit["code"],
                "kit_quantity": kit_quantity,
                "discount_bp": kit["discount_bp"],
                "application_id": int(cursor.lastrowid or 0),
            },
        )
        result = load_quote(conn, quote_id)
        result["kit_applications"] = fetch_all(
            conn,
            "SELECT a.*, k.code AS kit_code FROM quote_kit_applications a"
            " JOIN kits k ON k.id = a.kit_id WHERE a.quote_id = ? ORDER BY a.id",
            (quote_id,),
        )
        return result


def hire_kit_applications(conn: sqlite3.Connection, hire_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT a.*, k.code AS kit_code, k.name AS kit_name"
        " FROM hire_kit_applications a JOIN kits k ON k.id = a.kit_id"
        " WHERE a.hire_id = ? ORDER BY a.id",
        (hire_id,),
    )


def kit_return_completeness(db: Database, hire_id: int) -> Row:
    """Kit units accounted for vs expected, per ingredient.

    Expected quantities come from the applications and the kit recipe
    as it stands; accounted quantities are the hire line's returned +
    damaged + lost, capped at expected (units added outside the kit
    do not make a kit more than complete). A hire with no kit
    applications is vacuously complete with zero expected units.
    """
    with db.read() as conn:
        hire = _hire_row(conn, hire_id)
        applications = hire_kit_applications(conn, hire_id)
        expected: dict[str, Row] = {}
        for application in applications:
            for item in kit_items(conn, int(application["kit_id"])):
                sku = str(item["sku"])
                entry = expected.setdefault(
                    sku,
                    {
                        "sku": sku,
                        "expected": 0,
                        "returned": 0,
                        "damaged": 0,
                        "lost": 0,
                        "outstanding": 0,
                    },
                )
                entry["expected"] = int(entry["expected"]) + int(item["quantity"]) * int(
                    application["kit_quantity"]
                )
        lines = {str(line["sku"]): line for line in _lines(conn, hire_id)}
    items = []
    for sku in sorted(expected):
        entry = expected[sku]
        line = lines.get(sku)
        accounted = 0
        if line is not None:
            for field, column in (
                ("returned", "returned_quantity"),
                ("damaged", "damaged_quantity"),
                ("lost", "lost_quantity"),
            ):
                entry[field] = min(int(line[column]), int(entry["expected"]) - accounted)
                accounted += int(entry[field])
        entry["outstanding"] = int(entry["expected"]) - accounted
        items.append(entry)
    return {
        "hire_id": hire_id,
        "reference": hire["reference"],
        "status": hire["status"],
        "applications": applications,
        "items": items,
        "expected_units": sum(int(item["expected"]) for item in items),
        "outstanding_units": sum(int(item["outstanding"]) for item in items),
        "damaged_units": sum(int(item["damaged"]) for item in items),
        "lost_units": sum(int(item["lost"]) for item in items),
        "complete": all(int(item["outstanding"]) == 0 for item in items),
    }


def kit_price_preview(
    db: Database,
    *,
    kit_id: int,
    customer_id: int,
    on_date: date,
    weeks: int,
    kit_quantity: int = 1,
) -> Row:
    """What a kit would cost this customer, without applying it.

    Uses the same resolution and discount order as applying the kit,
    so the preview cannot promise a price the application would not
    charge. ``saving_cents`` compares against the undiscounted
    resolved rates for the same components.
    """
    require_positive_int(weeks, field="weeks")
    require_positive_int(kit_quantity, field="kit quantity")
    with db.read() as conn:
        kit = require_active_kit(conn, kit_id)
        if not fetch_one(conn, "SELECT id FROM customers WHERE id = ?", (customer_id,)):
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        lines: list[Row] = []
        total = 0
        undiscounted = 0
        for item in kit_items(conn, kit_id):
            component = fetch_one(
                conn, "SELECT * FROM components WHERE id = ?", (item["component_id"],)
            )
            assert component is not None
            pricing = resolve_rate(
                conn,
                customer_id=customer_id,
                component=component,
                on_date=on_date,
                weeks=weeks,
            )
            base_rate = int(pricing["weekly_rate_cents"])
            rate = apply_discount_bp(base_rate, int(kit["discount_bp"]))
            quantity = int(item["quantity"]) * kit_quantity
            lines.append(
                {
                    "sku": item["sku"],
                    "quantity": quantity,
                    "base_weekly_rate_cents": base_rate,
                    "weekly_rate_cents": rate,
                    "amount_cents": rate * quantity * weeks,
                }
            )
            total += rate * quantity * weeks
            undiscounted += base_rate * quantity * weeks
    return {
        "kit_id": kit_id,
        "code": kit["code"],
        "customer_id": customer_id,
        "on_date": on_date.isoformat(),
        "weeks": weeks,
        "kit_quantity": kit_quantity,
        "discount_bp": kit["discount_bp"],
        "lines": lines,
        "total_cents": total,
        "undiscounted_cents": undiscounted,
        "saving_cents": undiscounted - total,
    }


def kit_usage(db: Database) -> list[Row]:
    """How often each kit has been applied, hires and quotes apart."""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT k.id AS kit_id, k.code, k.status,"
            " COALESCE((SELECT SUM(kit_quantity) FROM hire_kit_applications h"
            "           WHERE h.kit_id = k.id), 0) AS hire_kits,"
            " COALESCE((SELECT SUM(kit_quantity) FROM quote_kit_applications q"
            "           WHERE q.kit_id = k.id), 0) AS quote_kits,"
            " (SELECT COUNT(*) FROM kit_items ki WHERE ki.kit_id = k.id) AS item_count"
            " FROM kits k ORDER BY hire_kits DESC, quote_kits DESC, k.code",
        )


def remove_kit_from_hire(db: Database, *, actor: str, hire_id: int, application_id: int) -> Row:
    """Undo one kit application on a draft hire.

    Ingredient lines are decremented by exactly what the application
    added; if a line has since been reduced below that, the removal
    is refused rather than guessing which units were the kit's.
    Reserved hires are refused: uncommitting stock is a cancellation
    decision, not an edit.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        if hire["status"] != "draft":
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; kit applications "
                "can only be removed while draft",
                code="kit_application_locked",
            )
        application = fetch_one(
            conn,
            "SELECT * FROM hire_kit_applications WHERE id = ? AND hire_id = ?",
            (application_id, hire_id),
        )
        if application is None:
            raise NotFoundError(
                f"hire {hire['reference']} has no kit application {application_id}",
                code="kit_application_not_found",
            )
        kit = fetch_one(conn, "SELECT * FROM kits WHERE id = ?", (application["kit_id"],))
        assert kit is not None
        for item in kit_items(conn, int(application["kit_id"])):
            needed = int(item["quantity"]) * int(application["kit_quantity"])
            line = fetch_one(
                conn,
                "SELECT * FROM hire_lines WHERE hire_id = ? AND component_id = ?",
                (hire_id, item["component_id"]),
            )
            if line is None or int(line["quantity"]) < needed:
                raise ConflictError(
                    f"line for {item['sku']} no longer holds the {needed} unit(s) "
                    "the kit added; remove lines manually",
                    code="kit_application_lines_changed",
                )
            if int(line["quantity"]) == needed:
                conn.execute("DELETE FROM hire_lines WHERE id = ?", (line["id"],))
            else:
                conn.execute(
                    "UPDATE hire_lines SET quantity = quantity - ? WHERE id = ?",
                    (needed, line["id"]),
                )
        conn.execute("DELETE FROM hire_kit_applications WHERE id = ?", (application_id,))
        db.audit(
            conn,
            actor=actor,
            action="kit.remove_hire",
            entity_type="hire",
            entity_id=hire_id,
            detail={
                "kit_code": kit["code"],
                "kit_quantity": application["kit_quantity"],
                "application_id": application_id,
            },
        )
    result = get_hire(db, hire_id)
    with db.read() as conn:
        result["kit_applications"] = hire_kit_applications(conn, hire_id)
    return result
