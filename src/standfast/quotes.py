"""Quotes: pricing a scaffold before it becomes a hire.

A quote is the commercial offer that precedes a hire contract::

    draft -> sent -> accepted -> converted (a draft hire now exists)
                  -> rejected
    draft/sent -> expired   (validity ran out)

Design decisions, explicit because quotes become contracts:

* **Lines price the hire period.** Component lines carry a quantity, a
  weekly rate and a number of weeks (defaulting to the quote's hire
  period); transport, erection, dismantle and manual lines are priced
  the same way with weeks defaulting to one, so a labour line is simply
  quantity x rate. Amounts are integer cents, tax is charged once on
  the subtotal rounded half up (as on invoices), and the deposit is
  reported on top of the total -- it is security held, not a discount,
  so ``total_due = total + deposit``.
* **Validity is enforced at acceptance, not just displayed.** A quote
  sent or accepted after ``valid_until`` is refused; expiring is an
  explicit transition so the record shows when the offer lapsed.
* **Conversion is atomic and once-only.** Converting an accepted quote
  creates the draft hire and its component lines and marks the quote
  converted in one transaction. A second conversion is a state error,
  and if any component has been retired since acceptance the whole
  conversion rolls back -- no half-created hire.
* **Manual lines do not become hire lines.** Transport and labour are
  priced on the quote but hold no stock; only component lines carry
  into the hire. They remain visible on the converted quote as the
  record of what was agreed.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from typing import Any

from standfast.billing import chargeable_weeks, tax_cents
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_range,
    require_tax_rate_basis_points,
)

QUOTE_STATUSES = ("draft", "sent", "accepted", "rejected", "expired", "converted")
#: Line kinds a person adds by hand; component lines name a stocked SKU.
MANUAL_LINE_KINDS = ("transport", "erection", "dismantle", "manual")
LINE_KINDS = ("component", *MANUAL_LINE_KINDS)


def _quote_row(conn: sqlite3.Connection, quote_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT q.*, c.name AS customer_name, s.name AS site_name,"
        " h.reference AS converted_hire_reference"
        " FROM quotes q JOIN customers c ON c.id = q.customer_id"
        " LEFT JOIN sites s ON s.id = q.site_id"
        " LEFT JOIN hires h ON h.id = q.converted_hire_id WHERE q.id = ?",
        (quote_id,),
    )
    if row is None:
        raise NotFoundError(f"quote {quote_id} does not exist", code="quote_not_found")
    return _enrich(row)


def _enrich(row: Row) -> Row:
    """Derived fields: amount due including deposit, parsed design."""
    row["total_due_cents"] = int(row["total_cents"]) + int(row["deposit_cents"])
    design_json = row.pop("design_json", None)
    row["design"] = json.loads(str(design_json)) if design_json else None
    return row


def quote_lines(conn: sqlite3.Connection, quote_id: int) -> list[Row]:
    return fetch_all(conn, "SELECT * FROM quote_lines WHERE quote_id = ? ORDER BY id", (quote_id,))


def load_quote(conn: sqlite3.Connection, quote_id: int) -> Row:
    """One quote with its lines; shared with quote-from-design."""
    quote = _quote_row(conn, quote_id)
    quote["lines"] = quote_lines(conn, quote_id)
    return quote


def recompute_quote_totals(conn: sqlite3.Connection, quote_id: int) -> None:
    """Re-derive subtotal/tax/total from the lines, inside the caller's tx."""
    row = fetch_one(conn, "SELECT tax_rate_basis_points FROM quotes WHERE id = ?", (quote_id,))
    assert row is not None
    subtotal_row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(amount_cents), 0) AS subtotal FROM quote_lines WHERE quote_id = ?",
        (quote_id,),
    )
    assert subtotal_row is not None
    subtotal = int(subtotal_row["subtotal"])
    tax = tax_cents(subtotal, int(row["tax_rate_basis_points"]))
    conn.execute(
        "UPDATE quotes SET subtotal_cents = ?, tax_cents = ?, total_cents = ? WHERE id = ?",
        (subtotal, tax, subtotal + tax, quote_id),
    )


def create_quote(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    valid_until: date,
    hire_start_date: date,
    hire_end_date: date,
    site_id: int | None = None,
    deposit_cents: int = 0,
    tax_rate_basis_points: int = 0,
    notes: str | None = None,
    design: dict[str, Any] | None = None,
) -> Row:
    """Create a draft quote for a customer and hire period.

    The hire period fixes ``hire_weeks`` (weekly billing, one-week
    minimum) at quote time, so the priced weeks cannot drift if the
    period is later renegotiated -- that is a new quote. A closed
    customer cannot be quoted; an on-hold customer can, since a quote
    commits no stock and the hold may lift before acceptance.
    """
    actor = require_actor(actor)
    require_date_range(
        hire_start_date, hire_end_date, start_field="hire start date", end_field="hire end date"
    )
    require_non_negative_cents(deposit_cents, field="deposit")
    require_tax_rate_basis_points(tax_rate_basis_points)
    weeks = chargeable_weeks(hire_start_date, hire_end_date)
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if customer["status"] == "closed":
            raise ConflictError(
                f"customer {customer_id} is closed and cannot be quoted",
                code="customer_closed",
            )
        if site_id is not None:
            site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
            if site is None:
                raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
            if int(site["customer_id"]) != customer_id:
                raise ValidationError(
                    f"site {site_id} belongs to customer {site['customer_id']}, "
                    f"not customer {customer_id}",
                    code="site_customer_mismatch",
                )
        cursor = conn.execute(
            "INSERT INTO quotes (reference, customer_id, site_id, valid_until,"
            " hire_start_date, hire_end_date, hire_weeks, deposit_cents,"
            " tax_rate_basis_points, design_json, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                site_id,
                valid_until.isoformat(),
                hire_start_date.isoformat(),
                hire_end_date.isoformat(),
                weeks,
                deposit_cents,
                tax_rate_basis_points,
                json.dumps(design, sort_keys=True) if design is not None else None,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        quote_id = int(cursor.lastrowid or 0)
        reference = f"Q-{quote_id:06d}"
        conn.execute("UPDATE quotes SET reference = ? WHERE id = ?", (reference, quote_id))
        db.audit(
            conn,
            actor=actor,
            action="quote.create",
            entity_type="quote",
            entity_id=quote_id,
            detail={
                "reference": reference,
                "customer_id": customer_id,
                "valid_until": valid_until.isoformat(),
                "hire_weeks": weeks,
                "from_design": design is not None,
            },
        )
        return load_quote(conn, quote_id)


def get_quote(db: Database, quote_id: int) -> Row:
    with db.read() as conn:
        return load_quote(conn, quote_id)


def list_quotes(
    db: Database, *, status: str | None = None, customer_id: int | None = None
) -> list[Row]:
    """Quotes in reference order, with line counts but not the lines."""
    if status is not None and status not in QUOTE_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(QUOTE_STATUSES)}", code="status_invalid"
        )
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT q.*, c.name AS customer_name, s.name AS site_name,"
            " h.reference AS converted_hire_reference,"
            " (SELECT COUNT(*) FROM quote_lines ql WHERE ql.quote_id = q.id) AS line_count"
            " FROM quotes q JOIN customers c ON c.id = q.customer_id"
            " LEFT JOIN sites s ON s.id = q.site_id"
            " LEFT JOIN hires h ON h.id = q.converted_hire_id"
            " WHERE (? IS NULL OR q.status = ?)"
            " AND (? IS NULL OR q.customer_id = ?) ORDER BY q.id",
            (status, status, customer_id, customer_id),
        )
    return [_enrich(row) for row in rows]
