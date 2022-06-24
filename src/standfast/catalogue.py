"""Customers, sites and the component catalogue.

A component is a stocked line the yard hires out by quantity -- steel
tubes, couplers, scaffold boards, ladders. Stock is tracked in four pools:
owned (``stock_total``), damaged awaiting repair, lost, and committed to
live hires. Availability is always derived from those pools in SQL, never
stored, so it cannot drift from the hire lines that explain it.
"""

from __future__ import annotations

import re
import sqlite3

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.receivables import outstanding_balance_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_non_negative_int,
    require_payment_terms_days,
    require_sku,
    require_text,
)

CATEGORIES = ("tube", "coupler", "board", "fitting", "ladder", "access", "protection", "other")
CUSTOMER_STATUSES = ("active", "on_hold", "closed")
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _component_by_id(conn: sqlite3.Connection, component_id: int) -> Row | None:
    return fetch_one(conn, "SELECT * FROM component_availability WHERE id = ?", (component_id,))


def _component_by_sku(conn: sqlite3.Connection, sku: str) -> Row | None:
    return fetch_one(conn, "SELECT * FROM component_availability WHERE sku = ?", (sku,))


def _clean_email(email: str | None) -> str | None:
    cleaned = optional_text(email, field="email", max_length=254)
    if cleaned is not None and not _EMAIL_PATTERN.match(cleaned):
        raise ValidationError(f"email is not valid: {email!r}", code="email_invalid")
    return cleaned


# -- customers ---------------------------------------------------------------


def create_customer(
    db: Database,
    *,
    actor: str,
    name: str,
    contact_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    credit_limit_cents: int = 0,
    payment_terms_days: int = 30,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="customer name")
    clean_email = _clean_email(email)
    require_non_negative_cents(credit_limit_cents, field="credit limit")
    require_payment_terms_days(payment_terms_days)
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO customers (name, contact_name, email, phone, address,"
            " credit_limit_cents, payment_terms_days, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                optional_text(contact_name, field="contact name"),
                clean_email,
                optional_text(phone, field="phone", max_length=50),
                optional_text(address, field="address"),
                credit_limit_cents,
                payment_terms_days,
                db.now_iso(),
            ),
        )
        customer_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="customer.create",
            entity_type="customer",
            entity_id=customer_id,
            detail={"name": clean_name},
        )
        row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    assert row is not None
    return row


def get_customer(db: Database, customer_id: int) -> Row:
    with db.read() as conn:
        row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    if row is None:
        raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
    return row


def list_customers(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None and status not in CUSTOMER_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(CUSTOMER_STATUSES)}", code="status_invalid"
        )
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM customers WHERE (? IS NULL OR status = ?) ORDER BY name, id",
            (status, status),
        )


def update_customer(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    name: str | None = None,
    contact_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    credit_limit_cents: int | None = None,
    payment_terms_days: int | None = None,
) -> Row:
    """Update the fields given; omitted fields keep their values.

    Passing an empty string clears an optional field. An update with
    no fields at all is refused -- a no-op in the audit trail would be
    noise. Status changes go through :func:`set_customer_status`,
    which owns the closing guards.
    """
    actor = require_actor(actor)
    updates: dict[str, object] = {}
    if name is not None:
        updates["name"] = require_text(name, field="customer name")
    if contact_name is not None:
        updates["contact_name"] = optional_text(contact_name, field="contact name")
    if email is not None:
        updates["email"] = _clean_email(email)
    if phone is not None:
        updates["phone"] = optional_text(phone, field="phone", max_length=50)
    if address is not None:
        updates["address"] = optional_text(address, field="address")
    if credit_limit_cents is not None:
        updates["credit_limit_cents"] = require_non_negative_cents(
            credit_limit_cents, field="credit limit"
        )
    if payment_terms_days is not None:
        updates["payment_terms_days"] = require_payment_terms_days(payment_terms_days)
    if not updates:
        raise ValidationError("nothing to update", code="customer_update_empty")
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if row is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE customers SET {assignments} WHERE id = ?",  # noqa: S608 - fixed columns
            (*updates.values(), customer_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="customer.update",
            entity_type="customer",
            entity_id=customer_id,
            detail={"fields": sorted(updates)},
        )
        updated = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    assert updated is not None
    return updated


def set_customer_status(db: Database, *, actor: str, customer_id: int, status: str) -> Row:
    actor = require_actor(actor)
    if status not in CUSTOMER_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(CUSTOMER_STATUSES)}", code="status_invalid"
        )
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if row is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if status == "closed":
            live = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM hires WHERE customer_id = ?"
                " AND status IN ('draft', 'reserved', 'on_hire')",
                (customer_id,),
            )
            if live is not None and int(live["n"]) > 0:
                raise ConflictError(
                    f"customer {customer_id} still has {live['n']} live hire(s)",
                    code="customer_has_live_hires",
                )
            unpaid = outstanding_balance_cents(conn, customer_id)
            if unpaid > 0:
                raise ConflictError(
                    f"customer {customer_id} still owes {unpaid} cents on issued invoices",
                    code="customer_has_unpaid_invoices",
                )
        conn.execute("UPDATE customers SET status = ? WHERE id = ?", (status, customer_id))
        db.audit(
            conn,
            actor=actor,
            action="customer.status",
            entity_type="customer",
            entity_id=customer_id,
            detail={"from": row["status"], "to": status},
        )
        updated = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    assert updated is not None
    return updated


# -- sites -------------------------------------------------------------------


def create_site(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    name: str,
    address: str | None = None,
    access_notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="site name")
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT id FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        cursor = conn.execute(
            "INSERT INTO sites (customer_id, name, address, access_notes, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                customer_id,
                clean_name,
                optional_text(address, field="address"),
                optional_text(access_notes, field="access notes"),
                db.now_iso(),
            ),
        )
        site_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="site.create",
            entity_type="site",
            entity_id=site_id,
            detail={"customer_id": customer_id, "name": clean_name},
        )
        row = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
    assert row is not None
    return row


def list_sites(db: Database, *, customer_id: int | None = None) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM sites WHERE (? IS NULL OR customer_id = ?) ORDER BY name, id",
            (customer_id, customer_id),
        )


# -- components --------------------------------------------------------------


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
    reorder_point: int = 0,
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
    require_non_negative_int(reorder_point, field="reorder point")
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT id FROM components WHERE sku = ?", (clean_sku,))
        if existing is not None:
            raise ConflictError(f"component sku {clean_sku} already exists", code="sku_exists")
        cursor = conn.execute(
            "INSERT INTO components (sku, name, category, description, stock_total,"
            " weekly_hire_rate_cents, replacement_cost_cents, weight_grams, reorder_point,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_sku,
                clean_name,
                clean_category,
                optional_text(description, field="description"),
                stock_total,
                weekly_hire_rate_cents,
                replacement_cost_cents,
                weight_grams,
                reorder_point,
                db.now_iso(),
            ),
        )
        component_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="component.create",
            entity_type="component",
            entity_id=component_id,
            detail={"sku": clean_sku, "stock_total": stock_total},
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
    return row


def list_components(db: Database, *, category: str | None = None) -> list[Row]:
    if category is not None and category not in CATEGORIES:
        raise ValidationError(
            f"category must be one of {', '.join(CATEGORIES)}", code="category_invalid"
        )
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM component_availability WHERE (? IS NULL OR category = ?) ORDER BY sku",
            (category, category),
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
        floor = int(row["stock_damaged"]) + int(row["stock_lost"]) + int(row["committed"])
        if new_total < floor:
            raise ConflictError(
                f"stock for {clean_sku} cannot fall to {new_total}: {floor} unit(s) are "
                "committed, damaged or lost",
                code="stock_below_commitments",
            )
        conn.execute("UPDATE components SET stock_total = ? WHERE id = ?", (new_total, row["id"]))
        db.audit(
            conn,
            actor=actor,
            action="component.stock_adjust",
            entity_type="component",
            entity_id=int(row["id"]),
            detail={"sku": clean_sku, "delta": delta, "reason": clean_reason},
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
            actor=actor,
            action="component.repair",
            entity_type="component",
            entity_id=int(row["id"]),
            detail={"sku": clean_sku, "quantity": quantity},
        )
        updated = _component_by_id(conn, int(row["id"]))
    assert updated is not None
    return updated


def set_reorder_point(db: Database, *, actor: str, sku: str, reorder_point: int) -> Row:
    """Set the availability level at which purchasing should reorder.

    Zero means "not configured": the component never appears in
    reorder suggestions. The point is compared against available
    stock plus stock already on order (see
    :mod:`standfast.purchasing_reports`), so it is the buffer the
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
            actor=actor,
            action="component.reorder_point",
            entity_type="component",
            entity_id=int(row["id"]),
            detail={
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
    reorder_point: int | None = None,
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
    if reorder_point is not None:
        updates["reorder_point"] = require_non_negative_int(reorder_point, field="reorder point")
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
            actor=actor,
            action="component.update",
            entity_type="component",
            entity_id=int(row["id"]),
            detail={"sku": clean_sku, "fields": sorted(updates)},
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
            actor=actor,
            action="component.status",
            entity_type="component",
            entity_id=int(row["id"]),
            detail={"sku": clean_sku, "from": row["status"], "to": status},
        )
        updated = _component_by_id(conn, int(row["id"]))
    assert updated is not None
    return updated
