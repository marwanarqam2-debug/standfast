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
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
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
    return require_row(
        conn,
        "SELECT * FROM price_lists WHERE id = ?",
        (price_list_id,),
        f"price list {price_list_id} does not exist",
        code="price_list_not_found",
    )


def insert_price_list(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    name: str,
    valid_from: str | None,
    valid_to: str | None,
    notes: str | None,
) -> int:
    """Insert one price-list row; creation and cloning share the shape.

    The caller has already refused a duplicate name inside the same
    transaction; this is only the row itself, so the column list
    cannot drift between the two entry points.
    """
    cursor = conn.execute(
        "INSERT INTO price_lists (name, valid_from, valid_to, notes, created_by,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (name, valid_from, valid_to, notes, actor, db.now_iso()),
    )
    return int(cursor.lastrowid or 0)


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
        price_list_id = insert_price_list(
            conn,
            db,
            actor=actor,
            name=clean_name,
            valid_from=valid_from.isoformat() if valid_from else None,
            valid_to=valid_to.isoformat() if valid_to else None,
            notes=optional_text(notes, field="notes"),
        )
        db.audit(
            conn, actor, "price_list.create", "price_list", price_list_id, {"name": clean_name}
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
            actor,
            "price_list.status",
            "price_list",
            price_list_id,
            {"from": row["status"], "to": status},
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
            actor,
            "price_list.item_set",
            "price_list",
            price_list_id,
            {
                "sku": clean_sku,
                "old_rate_cents": old_rate,
                "new_rate_cents": weekly_rate_cents,
                "reason": clean_reason,
            },
        )
        return get_price_list_item(conn, price_list_id, clean_sku)


def get_price_list_item(conn: sqlite3.Connection, price_list_id: int, sku: str) -> Row:
    row = fetch_required(
        conn,
        "SELECT i.*, c.sku FROM price_list_items i"
        " JOIN components c ON c.id = i.component_id"
        " WHERE i.price_list_id = ? AND c.sku = ?",
        (price_list_id, sku),
    )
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
            actor,
            "price_list.item_remove",
            "price_list",
            price_list_id,
            {"sku": clean_sku, "reason": clean_reason},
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
            actor,
            "customer.pricing",
            "customer",
            customer_id,
            {
                "pricing_tier": pricing_tier,
                "discount_basis_points": discount_basis_points,
                "price_list_id": price_list_id,
                "clear_price_list": clear_price_list,
            },
        )
        row = fetch_required(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        return row


def update_price_list_validity(
    db: Database,
    *,
    actor: str,
    price_list_id: int,
    valid_from: date | None = None,
    valid_to: date | None = None,
    clear_valid_from: bool = False,
    clear_valid_to: bool = False,
) -> Row:
    """Move a list's validity window; archived lists are frozen."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = _price_list_row(conn, price_list_id)
        if row["status"] == "archived":
            raise ConflictError(
                f"price list {row['name']!r} is archived; its window is frozen",
                code="price_list_archived",
            )
        new_from = (
            None
            if clear_valid_from
            else valid_from.isoformat()
            if valid_from is not None
            else row["valid_from"]
        )
        new_to = (
            None
            if clear_valid_to
            else valid_to.isoformat()
            if valid_to is not None
            else row["valid_to"]
        )
        if new_from is not None and new_to is not None and new_to < new_from:
            raise ValidationError(
                "valid_to must not be before valid_from",
                code="price_list_validity_invalid",
            )
        conn.execute(
            "UPDATE price_lists SET valid_from = ?, valid_to = ? WHERE id = ?",
            (new_from, new_to, price_list_id),
        )
        db.audit(
            conn,
            actor,
            "price_list.validity",
            "price_list",
            price_list_id,
            {"valid_from": new_from, "valid_to": new_to},
        )
        return _price_list_row(conn, price_list_id)
