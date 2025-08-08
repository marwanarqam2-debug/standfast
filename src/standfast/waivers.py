"""Damage waivers: priced cover attached to a hire, exact claims.

The premium is basis points of the hire value (the quoted hire
total over the planned period), rounded half-up once. Terms and
hire value snapshot at attach: editing or archiving the product
afterwards never rewrites sold cover. A claim splits damage
exactly into excess the customer bears first, offset the waiver
absorbs up to the per-claim and remaining aggregate caps, and
the remainder the customer pays. Nothing is clamped silently --
every figure is stated on the claim record.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from fractions import Fraction

from standfast.billing import quote_hire
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.money import round_half_up
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_non_negative_int,
    require_positive_int,
    require_status,
    require_text,
)

PRODUCT_STATUSES = ("active", "archived")
WAIVER_STATUSES = ("active", "cancelled")
ATTACHABLE_HIRE_STATUSES = ("draft", "reserved", "on_hire")

_WAIVER_SELECT = (
    "SELECT w.*, p.code AS product_code, p.name AS product_name,"
    " h.reference AS hire_reference, h.customer_id AS customer_id,"
    " c.name AS customer_name FROM hire_waivers w"
    " JOIN waiver_products p ON p.id = w.product_id"
    " JOIN hires h ON h.id = w.hire_id"
    " JOIN customers c ON c.id = h.customer_id"
)


def waiver_row(conn: sqlite3.Connection, waiver_id: int) -> Row:
    return require_row(
        conn,
        _WAIVER_SELECT + " WHERE w.id = ?",
        (waiver_id,),
        f"hire waiver {waiver_id} does not exist",
        code="waiver_not_found",
    )


def create_product(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    rate_bp: int,
    excess_cents: int = 0,
    cap_cents: int | None = None,
    aggregate_cap_cents: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_code = require_text(code, field="product code", max_length=30).upper()
    clean_name = require_text(name, field="product name")
    if not 0 <= rate_bp <= 10000:
        raise ValidationError(
            "waiver rate must be between 0 and 10000 basis points",
            code="waiver_rate_invalid",
        )
    require_non_negative_int(excess_cents, field="excess")
    for label, cap in (("per-claim cap", cap_cents), ("aggregate cap", aggregate_cap_cents)):
        if cap is not None:
            require_positive_int(cap, field=label)
    if (
        cap_cents is not None
        and aggregate_cap_cents is not None
        and aggregate_cap_cents < cap_cents
    ):
        raise ValidationError(
            "aggregate cap is below the per-claim cap", code="waiver_caps_invalid"
        )
    with db.transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM waiver_products WHERE code = ?", (clean_code,)
        ).fetchone()
        if existing:
            raise ConflictError(
                f"waiver product code {clean_code} already exists",
                code="waiver_product_duplicate",
            )
        cursor = conn.execute(
            "INSERT INTO waiver_products (code, name, rate_bp, excess_cents,"
            " cap_cents, aggregate_cap_cents, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_name,
                rate_bp,
                excess_cents,
                cap_cents,
                aggregate_cap_cents,
                optional_text(notes, field="product notes"),
                actor,
                db.now_iso(),
            ),
        )
        product_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "waiver.product_create",
            "waiver_product",
            product_id,
            {"code": clean_code, "rate_bp": rate_bp},
        )
        return require_row(
            conn,
            "SELECT * FROM waiver_products WHERE id = ?",
            (product_id,),
            "waiver product vanished",
            code="waiver_product_not_found",
        )


def list_products(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, PRODUCT_STATUSES, field="product status")
    return filtered_rows(
        db,
        "SELECT * FROM waiver_products",
        filters={"status = ?": status},
        suffix=" ORDER BY code",
    )


def archive_product(db: Database, *, actor: str, product_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        product = require_row(
            conn,
            "SELECT * FROM waiver_products WHERE id = ?",
            (product_id,),
            f"waiver product {product_id} does not exist",
            code="waiver_product_not_found",
        )
        require_status(
            product,
            ("active",),
            f"waiver product {product['code']} is already archived",
            code="waiver_product_transition_invalid",
        )
        conn.execute("UPDATE waiver_products SET status = 'archived' WHERE id = ?", (product_id,))
        db.audit(conn, actor, "waiver.product_archive", "waiver_product", product_id, {})
        return require_row(
            conn,
            "SELECT * FROM waiver_products WHERE id = ?",
            (product_id,),
            "waiver product vanished",
            code="waiver_product_not_found",
        )


def premium_cents(hire_value_cents: int, rate_bp: int) -> int:
    """Exact premium: hire value times rate, half-up once."""
    return round_half_up(Fraction(hire_value_cents * rate_bp, 10000))


def attach_waiver(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    product_id: int,
    attached_on: date,
) -> Row:
    """Attach cover to a live hire, snapshotting terms and value."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = require_row(
            conn,
            "SELECT * FROM hires WHERE id = ?",
            (hire_id,),
            f"hire {hire_id} does not exist",
            code="hire_not_found",
        )
        require_status(
            hire,
            ATTACHABLE_HIRE_STATUSES,
            f"hire {hire['reference']} is {hire['status']}; waiver cover attaches before off-hire",
            code="waiver_hire_transition_invalid",
        )
        product = require_row(
            conn,
            "SELECT * FROM waiver_products WHERE id = ?",
            (product_id,),
            f"waiver product {product_id} does not exist",
            code="waiver_product_not_found",
        )
        require_status(
            product,
            ("active",),
            f"waiver product {product['code']} is archived and cannot be sold",
            code="waiver_product_transition_invalid",
        )
        existing = conn.execute(
            "SELECT id FROM hire_waivers WHERE hire_id = ? AND status = 'active'",
            (hire_id,),
        ).fetchone()
        if existing:
            raise ConflictError(
                f"hire {hire['reference']} already carries an active waiver",
                code="waiver_already_attached",
            )
        lines = fetch_all(
            conn,
            "SELECT c.sku AS sku, l.quantity, l.weekly_rate_cents"
            " FROM hire_lines l JOIN components c ON c.id = l.component_id"
            " WHERE l.hire_id = ? ORDER BY c.sku",
            (hire_id,),
        )
        if not lines:
            raise StateError(
                f"hire {hire['reference']} has no lines to value cover against",
                code="waiver_hire_no_lines",
            )
        quote = quote_hire(
            [
                (str(line["sku"]), int(line["quantity"]), int(line["weekly_rate_cents"]))
                for line in lines
            ],
            start=date.fromisoformat(str(hire["start_date"])),
            end=date.fromisoformat(str(hire["expected_end_date"])),
        )
        hire_value = quote.hire_total_cents
        premium = premium_cents(hire_value, int(product["rate_bp"]))
        cursor = conn.execute(
            "INSERT INTO hire_waivers (reference, hire_id, product_id, rate_bp,"
            " excess_cents, cap_cents, aggregate_cap_cents, hire_value_cents,"
            " premium_cents, attached_by, attached_on, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hire_id,
                product_id,
                int(product["rate_bp"]),
                int(product["excess_cents"]),
                product["cap_cents"],
                product["aggregate_cap_cents"],
                hire_value,
                premium,
                actor,
                attached_on.isoformat(),
                db.now_iso(),
            ),
        )
        waiver_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "hire_waivers", waiver_id, "WVR")
        db.audit(
            conn,
            actor,
            "waiver.attach",
            "hire_waiver",
            waiver_id,
            {
                "reference": reference,
                "hire_id": hire_id,
                "product_code": product["code"],
                "hire_value_cents": hire_value,
                "premium_cents": premium,
            },
        )
        return waiver_row(conn, waiver_id)


def cancel_waiver(
    db: Database, *, actor: str, waiver_id: int, cancelled_on: date, reason: str
) -> Row:
    """Cancel cover with no claims; claimed cover stands as sold."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        waiver = waiver_row(conn, waiver_id)
        require_status(
            waiver,
            ("active",),
            f"waiver {waiver['reference']} is {waiver['status']}",
            code="waiver_transition_invalid",
        )
        claims = conn.execute(
            "SELECT COUNT(*) FROM waiver_claims WHERE hire_waiver_id = ?", (waiver_id,)
        ).fetchone()[0]
        if claims:
            raise StateError(
                f"waiver {waiver['reference']} has claims and cannot be cancelled",
                code="waiver_has_claims",
            )
        conn.execute(
            "UPDATE hire_waivers SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_on = ?, cancel_reason = ? WHERE id = ?",
            (actor, cancelled_on.isoformat(), clean_reason, waiver_id),
        )
        db.audit(
            conn,
            actor,
            "waiver.cancel",
            "hire_waiver",
            waiver_id,
            {"reason": clean_reason},
        )
        return waiver_row(conn, waiver_id)


def list_waivers(
    db: Database, *, status: str | None = None, hire_id: int | None = None
) -> list[Row]:
    if status is not None:
        require_choice(status, WAIVER_STATUSES, field="waiver status")
    return filtered_rows(
        db,
        _WAIVER_SELECT,
        filters={"w.status = ?": status, "w.hire_id = ?": hire_id},
        suffix=" ORDER BY w.attached_on, w.id",
    )


def get_waiver(db: Database, waiver_id: int) -> Row:
    with db.read() as conn:
        waiver = waiver_row(conn, waiver_id)
        waiver["claims"] = fetch_all(
            conn,
            "SELECT * FROM waiver_claims WHERE hire_waiver_id = ? ORDER BY claim_on, id",
            (waiver_id,),
        )
        waiver["offset_total_cents"] = sum(int(claim["offset_cents"]) for claim in waiver["claims"])
        aggregate = waiver["aggregate_cap_cents"]
        waiver["aggregate_remaining_cents"] = (
            int(aggregate) - waiver["offset_total_cents"] if aggregate is not None else None
        )
        return waiver
