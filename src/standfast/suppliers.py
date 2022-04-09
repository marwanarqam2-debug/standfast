"""Suppliers and their component price lists.

A supplier is who the yard buys replacement stock from. The price
list records, per component, what that supplier charges, how long
delivery takes and the smallest order they will accept; purchase
orders snapshot the price when a line is added, so a later price
change never rewrites an order already placed. A supplier with open
purchase orders cannot be made inactive -- the order still has to be
received or cancelled first.
"""

from __future__ import annotations

import re
import sqlite3

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_payment_terms_days,
    require_text,
)

SUPPLIER_STATUSES = ("active", "inactive")
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_email(email: str | None) -> str | None:
    cleaned = optional_text(email, field="email", max_length=254)
    if cleaned is not None and not _EMAIL_PATTERN.match(cleaned):
        raise ValidationError(f"email is not valid: {email!r}", code="email_invalid")
    return cleaned


def supplier_row(conn: sqlite3.Connection, supplier_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM suppliers WHERE id = ?", (supplier_id,))
    if row is None:
        raise NotFoundError(f"supplier {supplier_id} does not exist", code="supplier_not_found")
    return row


def require_active_supplier(conn: sqlite3.Connection, supplier_id: int) -> Row:
    row = supplier_row(conn, supplier_id)
    if row["status"] != "active":
        raise ConflictError(f"supplier {row['name']!r} is inactive", code="supplier_inactive")
    return row


def create_supplier(
    db: Database,
    *,
    actor: str,
    name: str,
    contact_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    payment_terms_days: int = 30,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="supplier name")
    clean_email = _clean_email(email)
    require_payment_terms_days(payment_terms_days)
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM suppliers WHERE name = ?", (clean_name,)) is not None:
            raise ConflictError(f"supplier {clean_name!r} already exists", code="supplier_exists")
        cursor = conn.execute(
            "INSERT INTO suppliers (name, contact_name, email, phone, address,"
            " payment_terms_days, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                optional_text(contact_name, field="contact name"),
                clean_email,
                optional_text(phone, field="phone", max_length=50),
                optional_text(address, field="address"),
                payment_terms_days,
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        supplier_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="supplier.create",
            entity_type="supplier",
            entity_id=supplier_id,
            detail={"name": clean_name},
        )
        return supplier_row(conn, supplier_id)


def get_supplier(db: Database, supplier_id: int) -> Row:
    """One supplier with its active price list attached."""
    with db.read() as conn:
        row = supplier_row(conn, supplier_id)
        row["prices"] = _price_rows(conn, supplier_id=supplier_id, include_inactive=False)
        return row


def list_suppliers(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, SUPPLIER_STATUSES, field="supplier status")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT s.*, COUNT(sc.id) AS priced_components FROM suppliers s"
            " LEFT JOIN supplier_components sc"
            "   ON sc.supplier_id = s.id AND sc.status = 'active'"
            " WHERE (? IS NULL OR s.status = ?) GROUP BY s.id ORDER BY s.name",
            (status, status),
        )


def _price_rows(
    conn: sqlite3.Connection,
    *,
    supplier_id: int | None = None,
    component_id: int | None = None,
    include_inactive: bool = False,
) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT sc.*, s.name AS supplier_name, c.sku, c.name AS component_name"
        " FROM supplier_components sc"
        " JOIN suppliers s ON s.id = sc.supplier_id"
        " JOIN components c ON c.id = sc.component_id"
        " WHERE (? IS NULL OR sc.supplier_id = ?)"
        " AND (? IS NULL OR sc.component_id = ?)"
        " AND (? OR sc.status = 'active')"
        " ORDER BY s.name, c.sku",
        (supplier_id, supplier_id, component_id, component_id, int(include_inactive)),
    )
