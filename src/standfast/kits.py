"""Kits: named bundles of components priced as one.

A kit fixes the recipe -- so many tubes, couplers and boards -- and
one discount in basis points off the resolved component rates.
Applying a kit to a hire or quote explodes it into ordinary
component lines (see :mod:`standfast.kit_apply`), so availability,
billing and returns keep working on components; the application row
records that the lines arrived together, which return-completeness
checks use.

Kit availability is the minimum over items of
``floor(available / quantity_per_kit)``: a kit is only as available
as its scarcest ingredient, and the limiting items are named rather
than hidden behind the number.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_positive_int,
    require_sku,
    require_text,
)

KIT_STATUSES = ("active", "retired")


def _require_discount(discount_bp: int) -> None:
    if isinstance(discount_bp, bool) or not 0 <= discount_bp <= 10000:
        raise ValidationError(
            "kit discount must be between 0 and 10000 basis points",
            code="kit_discount_invalid",
        )


def kit_row(conn: sqlite3.Connection, kit_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM kits WHERE id = ?", (kit_id,))
    if row is None:
        raise NotFoundError(f"kit {kit_id} does not exist", code="kit_not_found")
    return row


def kit_by_code(conn: sqlite3.Connection, code: str) -> Row:
    row = fetch_one(conn, "SELECT * FROM kits WHERE code = ?", (require_sku(code),))
    if row is None:
        raise NotFoundError(f"kit {code} does not exist", code="kit_not_found")
    return row


def kit_items(conn: sqlite3.Connection, kit_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT ki.*, c.sku, c.name AS component_name, c.status AS component_status,"
        " c.weekly_hire_rate_cents, c.replacement_cost_cents, c.weight_grams"
        " FROM kit_items ki JOIN components c ON c.id = ki.component_id"
        " WHERE ki.kit_id = ? ORDER BY c.sku",
        (kit_id,),
    )


def _enrich(conn: sqlite3.Connection, kit: Row) -> Row:
    items = kit_items(conn, int(kit["id"]))
    kit["items"] = items
    kit["item_count"] = len(items)
    kit["units_per_kit"] = sum(int(item["quantity"]) for item in items)
    kit["weight_grams_per_kit"] = sum(
        int(item["quantity"]) * int(item["weight_grams"] or 0) for item in items
    )
    kit["replacement_value_cents"] = sum(
        int(item["quantity"]) * int(item["replacement_cost_cents"]) for item in items
    )
    return kit


def create_kit(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    description: str | None = None,
    discount_bp: int = 0,
) -> Row:
    actor = require_actor(actor)
    clean_code = require_sku(code)
    clean_name = require_text(name, field="kit name")
    _require_discount(discount_bp)
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT id FROM kits WHERE code = ?", (clean_code,))
        if existing is not None:
            raise ConflictError(f"kit code {clean_code} is already used", code="kit_code_taken")
        cursor = conn.execute(
            "INSERT INTO kits (code, name, description, discount_bp, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_name,
                optional_text(description, field="kit description"),
                discount_bp,
                actor,
                db.now_iso(),
            ),
        )
        kit_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="kit.create",
            entity_type="kit",
            entity_id=kit_id,
            detail={"code": clean_code, "discount_bp": discount_bp},
        )
        return _enrich(conn, kit_row(conn, kit_id))


def get_kit(db: Database, kit_id: int) -> Row:
    with db.read() as conn:
        return _enrich(conn, kit_row(conn, kit_id))


def get_kit_by_code(db: Database, code: str) -> Row:
    with db.read() as conn:
        return _enrich(conn, kit_by_code(conn, code))


def list_kits(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None and status not in KIT_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(KIT_STATUSES)}", code="status_invalid"
        )
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM kits WHERE (? IS NULL OR status = ?) ORDER BY code",
            (status, status),
        )
        return [_enrich(conn, row) for row in rows]


def update_kit(
    db: Database,
    *,
    actor: str,
    kit_id: int,
    name: str | None = None,
    description: str | None = None,
    discount_bp: int | None = None,
) -> Row:
    """Revise name/description/discount; the code never changes."""
    actor = require_actor(actor)
    if name is None and description is None and discount_bp is None:
        raise ValidationError("nothing to update", code="kit_update_empty")
    if discount_bp is not None:
        _require_discount(discount_bp)
    with db.transaction() as conn:
        kit = kit_row(conn, kit_id)
        updates: dict[str, object] = {}
        if name is not None:
            updates["name"] = require_text(name, field="kit name")
        if description is not None:
            updates["description"] = optional_text(description, field="kit description")
        if discount_bp is not None:
            updates["discount_bp"] = discount_bp
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE kits SET {assignments}, updated_by = ?, updated_at = ? WHERE id = ?",  # noqa: S608
            (*updates.values(), actor, db.now_iso(), kit_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="kit.update",
            entity_type="kit",
            entity_id=kit_id,
            detail={"code": kit["code"], "fields": sorted(updates)},
        )
        return _enrich(conn, kit_row(conn, kit_id))


def set_kit_status(db: Database, *, actor: str, kit_id: int, status: str) -> Row:
    actor = require_actor(actor)
    if status not in KIT_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(KIT_STATUSES)}", code="status_invalid"
        )
    with db.transaction() as conn:
        kit = kit_row(conn, kit_id)
        if kit["status"] == status:
            raise ConflictError(
                f"kit {kit['code']} is already {status}", code="kit_status_unchanged"
            )
        conn.execute(
            "UPDATE kits SET status = ?, updated_by = ?, updated_at = ? WHERE id = ?",
            (status, actor, db.now_iso(), kit_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="kit.status",
            entity_type="kit",
            entity_id=kit_id,
            detail={"code": kit["code"], "from": kit["status"], "to": status},
        )
        return _enrich(conn, kit_row(conn, kit_id))


def require_active_kit(conn: sqlite3.Connection, kit_id: int) -> Row:
    """The kit, refusing retired kits and empty recipes for application."""
    kit = kit_row(conn, kit_id)
    if kit["status"] != "active":
        raise ConflictError(f"kit {kit['code']} is retired", code="kit_retired")
    if not kit_items(conn, kit_id):
        raise ValidationError(
            f"kit {kit['code']} has no items; add components before applying it",
            code="kit_empty",
        )
    return kit


def set_kit_item(db: Database, *, actor: str, kit_id: int, sku: str, quantity: int) -> Row:
    """Set one ingredient quantity (insert or replace), audited."""
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    with db.transaction() as conn:
        kit = kit_row(conn, kit_id)
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if component["status"] != "active":
            raise ConflictError(
                f"component {clean_sku} is retired and cannot join a kit",
                code="component_retired",
            )
        conn.execute(
            "INSERT INTO kit_items (kit_id, component_id, quantity, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (kit_id, component_id) DO UPDATE SET quantity = excluded.quantity",
            (kit_id, component["id"], quantity, actor, db.now_iso()),
        )
        db.audit(
            conn,
            actor=actor,
            action="kit.item_set",
            entity_type="kit",
            entity_id=kit_id,
            detail={"code": kit["code"], "sku": clean_sku, "quantity": quantity},
        )
        return _enrich(conn, kit_row(conn, kit_id))


def remove_kit_item(db: Database, *, actor: str, kit_id: int, sku: str) -> Row:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        kit = kit_row(conn, kit_id)
        cursor = conn.execute(
            "DELETE FROM kit_items WHERE kit_id = ? AND component_id ="
            " (SELECT id FROM components WHERE sku = ?)",
            (kit_id, clean_sku),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"kit {kit['code']} has no item {clean_sku}", code="kit_item_not_found"
            )
        db.audit(
            conn,
            actor=actor,
            action="kit.item_remove",
            entity_type="kit",
            entity_id=kit_id,
            detail={"code": kit["code"], "sku": clean_sku},
        )
        return _enrich(conn, kit_row(conn, kit_id))


def duplicate_kit(
    db: Database, *, actor: str, kit_id: int, code: str, name: str | None = None
) -> Row:
    """Copy a kit recipe under a new code; the copy starts active."""
    actor = require_actor(actor)
    clean_code = require_sku(code)
    with db.transaction() as conn:
        source = kit_row(conn, kit_id)
        if fetch_one(conn, "SELECT id FROM kits WHERE code = ?", (clean_code,)):
            raise ConflictError(f"kit code {clean_code} is already used", code="kit_code_taken")
        cursor = conn.execute(
            "INSERT INTO kits (code, name, description, discount_bp, status,"
            " created_by, created_at) VALUES (?, ?, ?, ?, 'active', ?, ?)",
            (
                clean_code,
                require_text(name, field="kit name") if name else source["name"],
                source["description"],
                source["discount_bp"],
                actor,
                db.now_iso(),
            ),
        )
        new_id = int(cursor.lastrowid or 0)
        conn.execute(
            "INSERT INTO kit_items (kit_id, component_id, quantity, created_by, created_at)"
            " SELECT ?, component_id, quantity, ?, ? FROM kit_items WHERE kit_id = ?",
            (new_id, actor, db.now_iso(), kit_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="kit.duplicate",
            entity_type="kit",
            entity_id=new_id,
            detail={"code": clean_code, "source_code": source["code"]},
        )
        return _enrich(conn, kit_row(conn, new_id))
