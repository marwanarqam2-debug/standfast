"""Customers and sites.

The component catalogue lives in :mod:`standfast.components`; its
public names are re-exported here so existing imports keep working.
"""

from __future__ import annotations

import re

from standfast.components import (
    CATEGORIES,
    COMPONENT_STATUSES,
    adjust_stock,
    create_component,
    get_component,
    list_components,
    repair_stock,
    set_component_status,
    set_reorder_point,
    update_component,
)
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.receivables import outstanding_balance_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_payment_terms_days,
    require_text,
)

__all__ = [
    "CATEGORIES",
    "COMPONENT_STATUSES",
    "CUSTOMER_STATUSES",
    "adjust_stock",
    "create_component",
    "create_customer",
    "create_site",
    "get_component",
    "get_customer",
    "list_components",
    "list_customers",
    "list_sites",
    "repair_stock",
    "set_component_status",
    "set_customer_status",
    "set_reorder_point",
    "update_component",
    "update_customer",
]

CUSTOMER_STATUSES = ("active", "on_hold", "closed")
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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
