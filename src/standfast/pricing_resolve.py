"""Rate resolution: duration discounts and the documented order.

Split from :mod:`standfast.pricing` (price-list administration) at
the resolution seam: this module answers "what rate does this line
get", pricing.py answers "what lists and discounts exist".
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.pricing import (
    _price_list_row,
    _record_history,
    apply_discount_bp,
    get_price_list,
)
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_positive_int,
    require_sku,
    require_text,
)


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
    price_list_id_override: int | None = None,
) -> Row:
    """Resolve one line's weekly rate; see module docstring for order.

    A framework contract's rate card overrides the customer's own
    price list: the contract is the more specific agreement.
    """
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
    list_id = price_list_id_override or customer["price_list_id"]
    if list_id is not None:
        stamp = on_date.isoformat()
        item = fetch_one(
            conn,
            "SELECT i.weekly_rate_cents, pl.id AS list_id FROM price_list_items i"
            " JOIN price_lists pl ON pl.id = i.price_list_id"
            " WHERE pl.id = ? AND i.component_id = ? AND pl.status = 'active'"
            " AND (pl.valid_from IS NULL OR pl.valid_from <= ?)"
            " AND (pl.valid_to IS NULL OR pl.valid_to >= ?)",
            (list_id, component["id"], stamp, stamp),
        )
        if item is not None:
            base = int(item["weekly_rate_cents"])
            source = "contract_price_list" if price_list_id_override else "price_list"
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
