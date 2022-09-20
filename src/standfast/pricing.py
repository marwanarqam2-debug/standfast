"""Pricing rules: price lists, customer discounts, duration discounts.

Resolution order for a hire/quote line (documented in
``docs/pricing.md`` and applied in :func:`resolve_rate`)::

    explicit rate on the line
      > customer's assigned active price list (valid on the date,
        item present)
      > standard catalogue weekly rate
    then customer discount, then duration discount, each rounded
    half up to whole cents. An explicit rate is final: discounts
    never stack on a rate a human typed.

The resolved rate is snapshotted onto the line, so later list edits
never reprice an existing hire or quote. Every list rate change is
recorded in ``price_change_history`` with its reason.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_text,
)

PRICE_LIST_STATUSES = ("draft", "active", "archived")
PRICING_TIERS = ("standard", "trade", "contract", "partner")


def apply_discount_bp(amount_cents: int, discount_basis_points: int) -> int:
    """``amount`` less ``discount`` bp, rounded half up, exact integers."""
    if not 0 <= discount_basis_points <= 10_000:
        raise ValidationError(
            f"discount must be 0-10000 basis points: {discount_basis_points}",
            code="discount_invalid",
        )
    if amount_cents < 0:
        raise ValidationError("amount must not be negative", code="int_negative")
    return (amount_cents * (10_000 - discount_basis_points) + 5_000) // 10_000


def _price_list_row(conn: sqlite3.Connection, price_list_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM price_lists WHERE id = ?", (price_list_id,))
    if row is None:
        raise NotFoundError(
            f"price list {price_list_id} does not exist", code="price_list_not_found"
        )
    return row


def create_price_list(
    db: Database,
    *,
    actor: str,
    name: str,
    valid_from: date | None = None,
    valid_to: date | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="price list name")
    if valid_from is not None and valid_to is not None and valid_to < valid_from:
        raise ValidationError(
            "valid_to must not be before valid_from", code="price_list_validity_invalid"
        )
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM price_lists WHERE name = ?", (clean_name,)):
            raise ConflictError(
                f"price list {clean_name!r} already exists", code="price_list_exists"
            )
        cursor = conn.execute(
            "INSERT INTO price_lists (name, valid_from, valid_to, notes, created_by,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                valid_from.isoformat() if valid_from else None,
                valid_to.isoformat() if valid_to else None,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        price_list_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="price_list.create",
            entity_type="price_list",
            entity_id=price_list_id,
            detail={"name": clean_name},
        )
        return _price_list_row(conn, price_list_id)


def set_price_list_status(db: Database, *, actor: str, price_list_id: int, status: str) -> Row:
    actor = require_actor(actor)
    require_choice(status, PRICE_LIST_STATUSES, field="price list status")
    with db.transaction() as conn:
        row = _price_list_row(conn, price_list_id)
        if row["status"] == "archived" and status != "archived":
            raise ConflictError(
                f"price list {row['name']!r} is archived and cannot be reopened",
                code="price_list_archived",
            )
        conn.execute("UPDATE price_lists SET status = ? WHERE id = ?", (status, price_list_id))
        db.audit(
            conn,
            actor=actor,
            action="price_list.status",
            entity_type="price_list",
            entity_id=price_list_id,
            detail={"from": row["status"], "to": status},
        )
        return _price_list_row(conn, price_list_id)


def list_price_lists(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, PRICE_LIST_STATUSES, field="price list status")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT pl.*, (SELECT COUNT(*) FROM price_list_items i"
            " WHERE i.price_list_id = pl.id) AS item_count,"
            " (SELECT COUNT(*) FROM customers c WHERE c.price_list_id = pl.id)"
            " AS customer_count FROM price_lists pl"
            " WHERE (? IS NULL OR pl.status = ?) ORDER BY pl.name",
            (status, status),
        )


def get_price_list(db: Database, price_list_id: int) -> Row:
    with db.read() as conn:
        row = _price_list_row(conn, price_list_id)
        row["items"] = fetch_all(
            conn,
            "SELECT i.*, c.sku, c.name AS component_name,"
            " c.weekly_hire_rate_cents AS standard_rate_cents"
            " FROM price_list_items i JOIN components c ON c.id = i.component_id"
            " WHERE i.price_list_id = ? ORDER BY c.sku",
            (price_list_id,),
        )
        return row


def _record_history(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    price_list_id: int | None,
    component_id: int,
    old_rate_cents: int | None,
    new_rate_cents: int | None,
    reason: str,
) -> None:
    conn.execute(
        "INSERT INTO price_change_history (price_list_id, component_id, old_rate_cents,"
        " new_rate_cents, reason, changed_by, changed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            price_list_id,
            component_id,
            old_rate_cents,
            new_rate_cents,
            reason,
            actor,
            db.now_iso(),
        ),
    )


def set_price_list_item(
    db: Database,
    *,
    actor: str,
    price_list_id: int,
    sku: str,
    weekly_rate_cents: int,
    reason: str = "manual",
) -> Row:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_non_negative_cents(weekly_rate_cents, field="weekly rate")
    clean_reason = require_text(reason, field="reason")
    with db.transaction() as conn:
        price_list = _price_list_row(conn, price_list_id)
        if price_list["status"] == "archived":
            raise ConflictError(
                f"price list {price_list['name']!r} is archived; its rates are frozen",
                code="price_list_archived",
            )
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        existing = fetch_one(
            conn,
            "SELECT * FROM price_list_items WHERE price_list_id = ? AND component_id = ?",
            (price_list_id, component["id"]),
        )
        old_rate = int(existing["weekly_rate_cents"]) if existing else None
        conn.execute(
            "INSERT INTO price_list_items (price_list_id, component_id, weekly_rate_cents,"
            " updated_by, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (price_list_id, component_id) DO UPDATE SET"
            " weekly_rate_cents = excluded.weekly_rate_cents,"
            " updated_by = excluded.updated_by, updated_at = excluded.updated_at",
            (price_list_id, component["id"], weekly_rate_cents, actor, db.now_iso()),
        )
        _record_history(
            conn,
            db,
            actor=actor,
            price_list_id=price_list_id,
            component_id=int(component["id"]),
            old_rate_cents=old_rate,
            new_rate_cents=weekly_rate_cents,
            reason=clean_reason,
        )
        db.audit(
            conn,
            actor=actor,
            action="price_list.item_set",
            entity_type="price_list",
            entity_id=price_list_id,
            detail={
                "sku": clean_sku,
                "old_rate_cents": old_rate,
                "new_rate_cents": weekly_rate_cents,
                "reason": clean_reason,
            },
        )
        return get_price_list_item(conn, price_list_id, clean_sku)


def get_price_list_item(conn: sqlite3.Connection, price_list_id: int, sku: str) -> Row:
    row = fetch_one(
        conn,
        "SELECT i.*, c.sku FROM price_list_items i"
        " JOIN components c ON c.id = i.component_id"
        " WHERE i.price_list_id = ? AND c.sku = ?",
        (price_list_id, sku),
    )
    assert row is not None
    return row


def remove_price_list_item(
    db: Database, *, actor: str, price_list_id: int, sku: str, reason: str = "manual"
) -> Row:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_reason = require_text(reason, field="reason")
    with db.transaction() as conn:
        price_list = _price_list_row(conn, price_list_id)
        if price_list["status"] == "archived":
            raise ConflictError(
                f"price list {price_list['name']!r} is archived; its rates are frozen",
                code="price_list_archived",
            )
        existing = fetch_one(
            conn,
            "SELECT i.* FROM price_list_items i JOIN components c ON c.id = i.component_id"
            " WHERE i.price_list_id = ? AND c.sku = ?",
            (price_list_id, clean_sku),
        )
        if existing is None:
            raise NotFoundError(
                f"price list {price_list_id} has no item for {clean_sku}",
                code="price_list_item_not_found",
            )
        conn.execute("DELETE FROM price_list_items WHERE id = ?", (existing["id"],))
        _record_history(
            conn,
            db,
            actor=actor,
            price_list_id=price_list_id,
            component_id=int(existing["component_id"]),
            old_rate_cents=int(existing["weekly_rate_cents"]),
            new_rate_cents=None,
            reason=clean_reason,
        )
        db.audit(
            conn,
            actor=actor,
            action="price_list.item_remove",
            entity_type="price_list",
            entity_id=price_list_id,
            detail={"sku": clean_sku, "reason": clean_reason},
        )
        return {"price_list_id": price_list_id, "removed_sku": clean_sku}


def price_history(
    db: Database, *, sku: str | None = None, price_list_id: int | None = None
) -> list[Row]:
    clean_sku = require_sku(sku) if sku is not None else None
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT h.*, c.sku, pl.name AS price_list_name FROM price_change_history h"
            " JOIN components c ON c.id = h.component_id"
            " LEFT JOIN price_lists pl ON pl.id = h.price_list_id"
            " WHERE (? IS NULL OR c.sku = ?) AND (? IS NULL OR h.price_list_id = ?)"
            " ORDER BY h.id",
            (clean_sku, clean_sku, price_list_id, price_list_id),
        )


def set_customer_pricing(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    pricing_tier: str | None = None,
    discount_basis_points: int | None = None,
    price_list_id: int | None = None,
    clear_price_list: bool = False,
) -> Row:
    """Assign a customer's tier, discount and/or price list.

    ``None`` leaves a field unchanged; ``clear_price_list`` unassigns
    the list explicitly (unassigning is a decision, not an omission).
    """
    actor = require_actor(actor)
    if pricing_tier is not None:
        require_choice(pricing_tier, PRICING_TIERS, field="pricing tier")
    if discount_basis_points is not None and not 0 <= discount_basis_points <= 10_000:
        raise ValidationError(
            f"discount must be 0-10000 basis points: {discount_basis_points}",
            code="discount_invalid",
        )
    if clear_price_list and price_list_id is not None:
        raise ValidationError(
            "pass either a price list or clear_price_list, not both",
            code="customer_pricing_conflict",
        )
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if price_list_id is not None:
            _price_list_row(conn, price_list_id)
        conn.execute(
            "UPDATE customers SET pricing_tier = COALESCE(?, pricing_tier),"
            " discount_basis_points = COALESCE(?, discount_basis_points),"
            " price_list_id = CASE WHEN ? THEN NULL ELSE COALESCE(?, price_list_id) END"
            " WHERE id = ?",
            (
                pricing_tier,
                discount_basis_points,
                1 if clear_price_list else 0,
                price_list_id,
                customer_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="customer.pricing",
            entity_type="customer",
            entity_id=customer_id,
            detail={
                "pricing_tier": pricing_tier,
                "discount_basis_points": discount_basis_points,
                "price_list_id": price_list_id,
                "clear_price_list": clear_price_list,
            },
        )
        row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        assert row is not None
        return row


def set_duration_discount(
    db: Database,
    *,
    actor: str,
    min_weeks: int,
    discount_basis_points: int,
    label: str | None = None,
) -> Row:
    actor = require_actor(actor)
    require_positive_int(min_weeks, field="minimum weeks")
    if not 0 <= discount_basis_points <= 10_000:
        raise ValidationError(
            f"discount must be 0-10000 basis points: {discount_basis_points}",
            code="discount_invalid",
        )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO duration_discounts (min_weeks, discount_basis_points, label,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (min_weeks) DO UPDATE SET"
            " discount_basis_points = excluded.discount_basis_points,"
            " label = excluded.label",
            (
                min_weeks,
                discount_basis_points,
                optional_text(label, field="label"),
                actor,
                db.now_iso(),
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="pricing.duration_discount",
            entity_type="duration_discount",
            entity_id=None,
            detail={"min_weeks": min_weeks, "discount_basis_points": discount_basis_points},
        )
        row = fetch_one(conn, "SELECT * FROM duration_discounts WHERE min_weeks = ?", (min_weeks,))
        assert row is not None
        return row


def remove_duration_discount(db: Database, *, actor: str, min_weeks: int) -> Row:
    actor = require_actor(actor)
    require_positive_int(min_weeks, field="minimum weeks")
    with db.transaction() as conn:
        cursor = conn.execute("DELETE FROM duration_discounts WHERE min_weeks = ?", (min_weeks,))
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"no duration discount at {min_weeks} weeks",
                code="duration_discount_not_found",
            )
        db.audit(
            conn,
            actor=actor,
            action="pricing.duration_discount_remove",
            entity_type="duration_discount",
            entity_id=None,
            detail={"min_weeks": min_weeks},
        )
        return {"removed_min_weeks": min_weeks}


def list_duration_discounts(db: Database) -> list[Row]:
    with db.read() as conn:
        return fetch_all(conn, "SELECT * FROM duration_discounts ORDER BY min_weeks")


def duration_discount_bp(conn: sqlite3.Connection, weeks: int) -> int:
    """Best (largest threshold not above ``weeks``) duration discount."""
    row = fetch_one(
        conn,
        "SELECT discount_basis_points FROM duration_discounts WHERE min_weeks <= ?"
        " ORDER BY min_weeks DESC LIMIT 1",
        (weeks,),
    )
    return int(row["discount_basis_points"]) if row is not None else 0


def resolve_rate(
    conn: sqlite3.Connection,
    *,
    customer_id: int,
    component: Row,
    on_date: date,
    weeks: int,
    explicit_rate_cents: int | None = None,
) -> Row:
    """Resolve one line's weekly rate; see module docstring for order."""
    if explicit_rate_cents is not None:
        require_non_negative_cents(explicit_rate_cents, field="weekly rate")
        return {
            "weekly_rate_cents": explicit_rate_cents,
            "source": "explicit",
            "base_rate_cents": explicit_rate_cents,
            "price_list_id": None,
            "customer_discount_basis_points": 0,
            "duration_discount_basis_points": 0,
        }
    customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    assert customer is not None
    base = int(component["weekly_hire_rate_cents"])
    source = "standard"
    price_list_id: int | None = None
    if customer["price_list_id"] is not None:
        stamp = on_date.isoformat()
        item = fetch_one(
            conn,
            "SELECT i.weekly_rate_cents, pl.id AS list_id FROM price_list_items i"
            " JOIN price_lists pl ON pl.id = i.price_list_id"
            " WHERE pl.id = ? AND i.component_id = ? AND pl.status = 'active'"
            " AND (pl.valid_from IS NULL OR pl.valid_from <= ?)"
            " AND (pl.valid_to IS NULL OR pl.valid_to >= ?)",
            (customer["price_list_id"], component["id"], stamp, stamp),
        )
        if item is not None:
            base = int(item["weekly_rate_cents"])
            source = "price_list"
            price_list_id = int(item["list_id"])
    customer_bp = int(customer["discount_basis_points"])
    duration_bp = duration_discount_bp(conn, weeks)
    rate = apply_discount_bp(apply_discount_bp(base, customer_bp), duration_bp)
    return {
        "weekly_rate_cents": rate,
        "source": source,
        "base_rate_cents": base,
        "price_list_id": price_list_id,
        "customer_discount_basis_points": customer_bp,
        "duration_discount_basis_points": duration_bp,
    }


def preview_rate(
    db: Database,
    *,
    customer_id: int,
    sku: str,
    on_date: date,
    weeks: int,
    explicit_rate_cents: int | None = None,
) -> Row:
    """Resolve a rate without writing anything (the pricing preview)."""
    require_positive_int(weeks, field="weeks")
    clean_sku = require_sku(sku)
    with db.read() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        result = resolve_rate(
            conn,
            customer_id=customer_id,
            component=component,
            on_date=on_date,
            weeks=weeks,
            explicit_rate_cents=explicit_rate_cents,
        )
    return {
        "customer_id": customer_id,
        "sku": clean_sku,
        "on_date": on_date.isoformat(),
        "weeks": weeks,
        **result,
    }


def clone_price_list(db: Database, *, actor: str, price_list_id: int, name: str) -> Row:
    """Copy a price list and its items into a new draft list.

    The clone starts as a draft even if the source is active, so a
    copied card never prices lines before someone reviews it. Item
    history is recorded on the clone with the clone as its reason.
    """
    actor = require_actor(actor)
    clean_name = require_text(name, field="price list name")
    with db.transaction() as conn:
        source = _price_list_row(conn, price_list_id)
        if fetch_one(conn, "SELECT id FROM price_lists WHERE name = ?", (clean_name,)):
            raise ConflictError(
                f"price list {clean_name!r} already exists", code="price_list_exists"
            )
        cursor = conn.execute(
            "INSERT INTO price_lists (name, valid_from, valid_to, notes, created_by,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                source["valid_from"],
                source["valid_to"],
                source["notes"],
                actor,
                db.now_iso(),
            ),
        )
        clone_id = int(cursor.lastrowid or 0)
        items = fetch_all(
            conn,
            "SELECT * FROM price_list_items WHERE price_list_id = ? ORDER BY component_id",
            (price_list_id,),
        )
        for item in items:
            conn.execute(
                "INSERT INTO price_list_items (price_list_id, component_id,"
                " weekly_rate_cents, updated_by, updated_at) VALUES (?, ?, ?, ?, ?)",
                (clone_id, item["component_id"], item["weekly_rate_cents"], actor, db.now_iso()),
            )
            _record_history(
                conn,
                db,
                actor=actor,
                price_list_id=clone_id,
                component_id=int(item["component_id"]),
                old_rate_cents=None,
                new_rate_cents=int(item["weekly_rate_cents"]),
                reason=f"cloned from {source['name']}",
            )
        db.audit(
            conn,
            actor=actor,
            action="price_list.clone",
            entity_type="price_list",
            entity_id=clone_id,
            detail={"source_id": price_list_id, "name": clean_name, "items": len(items)},
        )
    return get_price_list(db, clone_id)
