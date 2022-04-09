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
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_payment_terms_days,
    require_positive_int,
    require_sku,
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


def update_supplier(
    db: Database,
    *,
    actor: str,
    supplier_id: int,
    name: str | None = None,
    contact_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    payment_terms_days: int | None = None,
    notes: str | None = None,
) -> Row:
    """Update the fields given; omitted fields keep their values.

    Passing an empty string clears an optional field. Renaming onto
    another supplier's name is refused, as is an update that changes
    nothing at all -- a no-op in the audit trail would be noise.
    """
    actor = require_actor(actor)
    updates: dict[str, object] = {}
    if name is not None:
        updates["name"] = require_text(name, field="supplier name")
    if contact_name is not None:
        updates["contact_name"] = optional_text(contact_name, field="contact name")
    if email is not None:
        updates["email"] = _clean_email(email)
    if phone is not None:
        updates["phone"] = optional_text(phone, field="phone", max_length=50)
    if address is not None:
        updates["address"] = optional_text(address, field="address")
    if payment_terms_days is not None:
        updates["payment_terms_days"] = require_payment_terms_days(payment_terms_days)
    if notes is not None:
        updates["notes"] = optional_text(notes, field="notes")
    if not updates:
        raise ValidationError("nothing to update", code="supplier_update_empty")
    with db.transaction() as conn:
        supplier = supplier_row(conn, supplier_id)
        if "name" in updates and updates["name"] != supplier["name"]:
            clash = fetch_one(
                conn,
                "SELECT id FROM suppliers WHERE name = ? AND id != ?",
                (updates["name"], supplier_id),
            )
            if clash is not None:
                raise ConflictError(
                    f"supplier {updates['name']!r} already exists", code="supplier_exists"
                )
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE suppliers SET {assignments} WHERE id = ?",  # noqa: S608 - fixed columns
            (*updates.values(), supplier_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="supplier.update",
            entity_type="supplier",
            entity_id=supplier_id,
            detail={"fields": sorted(updates)},
        )
        return supplier_row(conn, supplier_id)


def set_supplier_status(db: Database, *, actor: str, supplier_id: int, status: str) -> Row:
    """Activate or deactivate a supplier.

    Deactivation is refused while purchase orders are still open
    (draft, sent or part-received): those orders must be received or
    cancelled first, so nothing is stranded with a supplier the yard
    no longer deals with.
    """
    actor = require_actor(actor)
    clean_status = require_choice(status, SUPPLIER_STATUSES, field="supplier status")
    with db.transaction() as conn:
        supplier = supplier_row(conn, supplier_id)
        if clean_status == "inactive" and supplier["status"] != "inactive":
            open_orders = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM purchase_orders WHERE supplier_id = ?"
                " AND status IN ('draft', 'sent', 'part_received')",
                (supplier_id,),
            )
            if open_orders is not None and int(open_orders["n"]) > 0:
                raise ConflictError(
                    f"supplier {supplier['name']!r} still has {open_orders['n']} "
                    "open purchase order(s)",
                    code="supplier_has_open_orders",
                )
        conn.execute("UPDATE suppliers SET status = ? WHERE id = ?", (clean_status, supplier_id))
        db.audit(
            conn,
            actor=actor,
            action="supplier.status",
            entity_type="supplier",
            entity_id=supplier_id,
            detail={"from": supplier["status"], "to": clean_status},
        )
        return supplier_row(conn, supplier_id)


def set_supplier_price(
    db: Database,
    *,
    actor: str,
    supplier_id: int,
    sku: str,
    unit_price_cents: int,
    lead_days: int = 0,
    minimum_order_quantity: int = 1,
    supplier_sku: str | None = None,
) -> Row:
    """Set (or replace) a supplier's price for one component.

    Re-pricing an existing row updates it in place and reactivates it
    if it had been withdrawn; purchase orders already placed keep the
    price they snapshotted. The supplier must be active and the
    component must exist -- pricing a retired component is allowed so
    a replacement line can be sourced before it is reactivated, but
    ordering it is a purchasing decision checked there.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_non_negative_cents(unit_price_cents, field="unit price")
    require_non_negative_int(lead_days, field="lead days")
    require_positive_int(minimum_order_quantity, field="minimum order quantity")
    with db.transaction() as conn:
        supplier = require_active_supplier(conn, supplier_id)
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        conn.execute(
            "INSERT INTO supplier_components (supplier_id, component_id, supplier_sku,"
            " unit_price_cents, lead_days, minimum_order_quantity, status, created_at,"
            " updated_at) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)"
            " ON CONFLICT (supplier_id, component_id) DO UPDATE SET"
            " supplier_sku = excluded.supplier_sku,"
            " unit_price_cents = excluded.unit_price_cents,"
            " lead_days = excluded.lead_days,"
            " minimum_order_quantity = excluded.minimum_order_quantity,"
            " status = 'active', updated_at = excluded.updated_at",
            (
                supplier_id,
                component["id"],
                optional_text(supplier_sku, field="supplier sku", max_length=64),
                unit_price_cents,
                lead_days,
                minimum_order_quantity,
                db.now_iso(),
                db.now_iso(),
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="supplier.price_set",
            entity_type="supplier",
            entity_id=supplier_id,
            detail={
                "supplier": supplier["name"],
                "sku": clean_sku,
                "unit_price_cents": unit_price_cents,
                "lead_days": lead_days,
                "minimum_order_quantity": minimum_order_quantity,
            },
        )
        rows = _price_rows(conn, supplier_id=supplier_id, component_id=int(component["id"]))
    assert rows
    return rows[0]


def remove_supplier_price(db: Database, *, actor: str, supplier_id: int, sku: str) -> Row:
    """Withdraw a price-list row without deleting its history."""
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        supplier_row(conn, supplier_id)
        component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        cursor = conn.execute(
            "UPDATE supplier_components SET status = 'inactive', updated_at = ?"
            " WHERE supplier_id = ? AND component_id = ? AND status = 'active'",
            (db.now_iso(), supplier_id, component["id"]),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"supplier {supplier_id} has no active price for {clean_sku}",
                code="supplier_price_not_found",
            )
        db.audit(
            conn,
            actor=actor,
            action="supplier.price_remove",
            entity_type="supplier",
            entity_id=supplier_id,
            detail={"sku": clean_sku},
        )
        rows = _price_rows(
            conn,
            supplier_id=supplier_id,
            component_id=int(component["id"]),
            include_inactive=True,
        )
    assert rows
    return rows[0]


def list_supplier_prices(
    db: Database,
    *,
    supplier_id: int | None = None,
    sku: str | None = None,
    include_inactive: bool = False,
) -> list[Row]:
    """Price-list rows by supplier and/or component, cheapest first per SKU."""
    with db.read() as conn:
        if supplier_id is not None:
            supplier_row(conn, supplier_id)
        component_id: int | None = None
        if sku is not None:
            clean_sku = require_sku(sku)
            component = fetch_one(conn, "SELECT id FROM components WHERE sku = ?", (clean_sku,))
            if component is None:
                raise NotFoundError(
                    f"component {clean_sku} does not exist", code="component_not_found"
                )
            component_id = int(component["id"])
        rows = _price_rows(
            conn,
            supplier_id=supplier_id,
            component_id=component_id,
            include_inactive=include_inactive,
        )
    rows.sort(
        key=lambda row: (str(row["sku"]), int(row["unit_price_cents"]), int(row["lead_days"]))
    )
    return rows


def price_for(conn: sqlite3.Connection, *, supplier_id: int, component_id: int) -> Row | None:
    """The active price row a purchase order line would snapshot, if any."""
    return fetch_one(
        conn,
        "SELECT * FROM supplier_components WHERE supplier_id = ? AND component_id = ?"
        " AND status = 'active'",
        (supplier_id, component_id),
    )
