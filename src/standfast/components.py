"""The component catalogue and its stock pools.

A component is a stocked line the yard hires out by quantity -- steel
tubes, couplers, scaffold boards, ladders. Stock is tracked in four
pools: owned (``stock_total``), damaged awaiting repair, lost,
quarantined after a failed component test, and
committed to live hires. Availability is always derived from those
pools in SQL, never stored, so it cannot drift from the hire lines
that explain it. Split from :mod:`standfast.catalogue` (customers and
sites) at the catalogue seam; catalogue re-exports these names.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_one, fetch_required, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_non_negative_int,
    require_sku,
    require_text,
)

CATEGORIES = ("tube", "coupler", "board", "fitting", "ladder", "access", "protection", "other")


def _component_by_id(conn: sqlite3.Connection, component_id: int) -> Row | None:
    return fetch_one(conn, "SELECT * FROM component_availability WHERE id = ?", (component_id,))


def _component_by_sku(conn: sqlite3.Connection, sku: str) -> Row | None:
    return fetch_one(conn, "SELECT * FROM component_availability WHERE sku = ?", (sku,))


def component_row(conn: sqlite3.Connection, sku: str) -> Row:
    """The component with ``sku`` or a typed not-found; one home.

    Workshop, yard stock and yard reports each carried an identical
    copy of this lookup; they call this instead.
    """
    return require_row(
        conn,
        "SELECT * FROM components WHERE sku = ?",
        (sku,),
        f"component {sku} does not exist",
        code="component_not_found",
    )


def stored_quantity(
    conn: sqlite3.Connection, *, component_id: int, location_id: int, pool: str
) -> int:
    """Units of a component shelved at a location in one condition pool."""
    row = fetch_one(
        conn,
        "SELECT quantity FROM component_locations"
        " WHERE component_id = ? AND location_id = ? AND condition_pool = ?",
        (component_id, location_id, pool),
    )
    return int(row["quantity"]) if row is not None else 0


def create_component(
    db: Database,
    *,
    actor: str,
    sku: str,
    name: str,
    category: str,
    stock_total: int = 0,
    weekly_hire_rate_cents: int = 0,
    replacement_cost_cents: int = 0,
    weight_grams: int = 0,
    volume_litres: int = 0,
    reorder_point: int = 0,
    expected_life_years: int = 0,
    description: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_name = require_text(name, field="component name")
    clean_category = category.strip().lower()
    if clean_category not in CATEGORIES:
        raise ValidationError(
            f"category must be one of {', '.join(CATEGORIES)}", code="category_invalid"
        )
    require_non_negative_int(stock_total, field="stock")
    require_non_negative_cents(weekly_hire_rate_cents, field="weekly hire rate")
    require_non_negative_cents(replacement_cost_cents, field="replacement cost")
    require_non_negative_int(weight_grams, field="weight")
    require_non_negative_int(volume_litres, field="volume")
    require_non_negative_int(reorder_point, field="reorder point")
    if not 0 <= expected_life_years <= 100:
        raise ValidationError(
            f"expected life must be 0-100 years: {expected_life_years}",
            code="expected_life_invalid",
        )
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT id FROM components WHERE sku = ?", (clean_sku,))
        if existing is not None:
            raise ConflictError(f"component sku {clean_sku} already exists", code="sku_exists")
        cursor = conn.execute(
            "INSERT INTO components (sku, name, category, description, stock_total,"
            " weekly_hire_rate_cents, replacement_cost_cents, weight_grams, volume_litres,"
            " reorder_point, expected_life_years, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_sku,
                clean_name,
                clean_category,
                optional_text(description, field="description"),
                stock_total,
                weekly_hire_rate_cents,
                replacement_cost_cents,
                weight_grams,
                volume_litres,
                reorder_point,
                expected_life_years,
                db.now_iso(),
            ),
        )
        component_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "component.create",
            "component",
            component_id,
            {"sku": clean_sku, "stock_total": stock_total},
        )
        row = _component_by_id(conn, component_id)
    assert row is not None
    return row


def get_component(db: Database, sku: str) -> Row:
    clean_sku = require_sku(sku)
    with db.read() as conn:
        row = _component_by_sku(conn, clean_sku)
        if row is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        tagged = fetch_required(
            conn,
            "SELECT COUNT(*) AS total,"
            " SUM(CASE WHEN status = 'in_yard' THEN 1 ELSE 0 END) AS in_yard,"
            " SUM(CASE WHEN status = 'on_hire' THEN 1 ELSE 0 END) AS on_hire"
            " FROM tagged_units WHERE component_id = ?"
            "   AND status NOT IN ('lost', 'retired')",
            (row["id"],),
        )
        row["tagged_units"] = int(tagged["total"])
        row["tagged_in_yard"] = int(tagged["in_yard"] or 0)
        row["tagged_on_hire"] = int(tagged["on_hire"] or 0)
        row["untagged_pool"] = (
            int(row["stock_total"]) - int(row["stock_lost"]) - int(tagged["total"])
        )
    return row


def list_components(db: Database, *, category: str | None = None) -> list[Row]:
    if category is not None and category not in CATEGORIES:
        raise ValidationError(
            f"category must be one of {', '.join(CATEGORIES)}", code="category_invalid"
        )
    return filtered_rows(
        db,
        "SELECT * FROM component_availability",
        filters={"category = ?": category},
        suffix=" ORDER BY sku",
    )


def adjust_stock(db: Database, *, actor: str, sku: str, delta: int, reason: str) -> Row:
    """Receive new stock (positive delta) or write stock off (negative).

    A write-off may not take owned stock below what is already committed,
    damaged or lost: those units are spoken for and must be resolved
    through the hire or repair that owns them.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_reason = require_text(reason, field="reason")
    if delta == 0:
        raise ValidationError("stock adjustment must not be zero", code="stock_delta_zero")
    with db.transaction() as conn:
        row = _component_by_sku(conn, clean_sku)
        if row is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        new_total = int(row["stock_total"]) + delta
        floor = (
            int(row["stock_damaged"])
            + int(row["stock_lost"])
            + int(row["stock_quarantined"])
            + int(row["committed"])
            + int(row["hp_committed"])
        )
        if new_total < floor:
            raise ConflictError(
                f"stock for {clean_sku} cannot fall to {new_total}: {floor} unit(s) are "
                "committed, damaged, lost or quarantined",
                code="stock_below_commitments",
            )
        conn.execute("UPDATE components SET stock_total = ? WHERE id = ?", (new_total, row["id"]))
        db.audit(
            conn,
            actor,
            "component.stock_adjust",
            "component",
            int(row["id"]),
            {"sku": clean_sku, "delta": delta, "reason": clean_reason},
        )
        updated = _component_by_id(conn, int(row["id"]))
    assert updated is not None
    return updated


def repair_stock(db: Database, *, actor: str, sku: str, quantity: int) -> Row:
    """Return damaged units to the available pool after repair.

    Units claimed by an open workshop repair order cannot be repaired
    directly: the order owns them until it completes, scraps or is
    cancelled, so the pools and the workshop record cannot disagree.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    if quantity <= 0:
        raise ValidationError("repair quantity must be positive", code="int_not_positive")
    with db.transaction() as conn:
        row = _component_by_sku(conn, clean_sku)
        if row is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if quantity > int(row["stock_damaged"]):
            raise ConflictError(
                f"only {row['stock_damaged']} damaged unit(s) of {clean_sku} await repair",
                code="repair_exceeds_damaged",
            )
        claimed_row = fetch_one(
            conn,
            "SELECT COALESCE(SUM(quantity), 0) AS claimed FROM repair_orders"
            " WHERE component_id = ?"
            " AND status IN ('queued', 'in_progress', 'awaiting_parts')",
            (row["id"],),
        )
        claimed = int(claimed_row["claimed"]) if claimed_row is not None else 0
        if quantity > int(row["stock_damaged"]) - claimed:
            raise ConflictError(
                f"{claimed} damaged unit(s) of {clean_sku} are claimed by open "
                "repair orders; complete or cancel those first",
                code="repair_claimed_by_workshop",
            )
        conn.execute(
            "UPDATE components SET stock_damaged = stock_damaged - ? WHERE id = ?",
            (quantity, row["id"]),
        )
        db.audit(
            conn,
            actor,
            "component.repair",
            "component",
            int(row["id"]),
            {"sku": clean_sku, "quantity": quantity},
        )
        updated = _component_by_id(conn, int(row["id"]))
    assert updated is not None
    return updated


def set_reorder_point(db: Database, *, actor: str, sku: str, reorder_point: int) -> Row:
    """Set the availability level at which purchasing should reorder.

    Zero means "not configured": the component never appears in
    reorder suggestions. The point is compared against available
    stock plus stock already on order (see
    :mod:`standfast.analytics.purchasing`), so it is the buffer the
    yard wants left after committed hires are covered.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_non_negative_int(reorder_point, field="reorder point")
    with db.transaction() as conn:
        row = _component_by_sku(conn, clean_sku)
        if row is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        conn.execute(
            "UPDATE components SET reorder_point = ? WHERE id = ?",
            (reorder_point, row["id"]),
        )
        db.audit(
            conn,
            actor,
            "component.reorder_point",
            "component",
            int(row["id"]),
            {
                "sku": clean_sku,
                "from": row["reorder_point"],
                "to": reorder_point,
            },
        )
        updated = _component_by_id(conn, int(row["id"]))
    assert updated is not None
    return updated


COMPONENT_STATUSES = ("active", "retired")


def update_component(
    db: Database,
    *,
    actor: str,
    sku: str,
    name: str | None = None,
    category: str | None = None,
    description: str | None = None,
    weekly_hire_rate_cents: int | None = None,
    replacement_cost_cents: int | None = None,
    weight_grams: int | None = None,
    volume_litres: int | None = None,
    reorder_point: int | None = None,
    expected_life_years: int | None = None,
) -> Row:
    """Update catalogue fields; omitted fields keep their values.

    Stock quantities are deliberately not updatable here: owned stock
    moves through :func:`adjust_stock` with a reason, and the damaged
    pool through repair, so every quantity change explains itself.
    Passing an empty description clears it.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    updates: dict[str, object] = {}
    if name is not None:
        updates["name"] = require_text(name, field="component name")
    if category is not None:
        clean_category = category.strip().lower()
        if clean_category not in CATEGORIES:
            raise ValidationError(
                f"category must be one of {', '.join(CATEGORIES)}", code="category_invalid"
            )
        updates["category"] = clean_category
    if description is not None:
        updates["description"] = optional_text(description, field="description")
    if weekly_hire_rate_cents is not None:
        updates["weekly_hire_rate_cents"] = require_non_negative_cents(
            weekly_hire_rate_cents, field="weekly hire rate"
        )
    if replacement_cost_cents is not None:
        updates["replacement_cost_cents"] = require_non_negative_cents(
            replacement_cost_cents, field="replacement cost"
        )
    if weight_grams is not None:
        updates["weight_grams"] = require_non_negative_int(weight_grams, field="weight")
    if volume_litres is not None:
        updates["volume_litres"] = require_non_negative_int(volume_litres, field="volume")
    if reorder_point is not None:
        updates["reorder_point"] = require_non_negative_int(reorder_point, field="reorder point")
    if expected_life_years is not None:
        if not 0 <= expected_life_years <= 100:
            raise ValidationError(
                f"expected life must be 0-100 years: {expected_life_years}",
                code="expected_life_invalid",
            )
        updates["expected_life_years"] = expected_life_years
    if not updates:
        raise ValidationError("nothing to update", code="component_update_empty")
    with db.transaction() as conn:
        row = _component_by_sku(conn, clean_sku)
        if row is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE components SET {assignments} WHERE id = ?",  # noqa: S608 - fixed columns
            (*updates.values(), row["id"]),
        )
        db.audit(
            conn,
            actor,
            "component.update",
            "component",
            int(row["id"]),
            {"sku": clean_sku, "fields": sorted(updates)},
        )
        updated = _component_by_id(conn, int(row["id"]))
    assert updated is not None
    return updated


def set_component_status(db: Database, *, actor: str, sku: str, status: str) -> Row:
    """Retire or reactivate a component.

    Retiring is refused while units are committed to live hires: the
    hire still has to be returned, invoiced and closed against a
    catalogue line that means something. Retired components cannot be
    hired, quoted, ordered or moved (checked in those services).
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    if status not in COMPONENT_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(COMPONENT_STATUSES)}", code="status_invalid"
        )
    with db.transaction() as conn:
        row = _component_by_sku(conn, clean_sku)
        if row is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if status == "retired" and row["status"] != "retired" and int(row["committed"]) > 0:
            raise ConflictError(
                f"component {clean_sku} still has {row['committed']} unit(s) committed "
                "to live hires",
                code="component_has_commitments",
            )
        conn.execute("UPDATE components SET status = ? WHERE id = ?", (status, row["id"]))
        db.audit(
            conn,
            actor,
            "component.status",
            "component",
            int(row["id"]),
            {"sku": clean_sku, "from": row["status"], "to": status},
        )
        updated = _component_by_id(conn, int(row["id"]))
    assert updated is not None
    return updated
