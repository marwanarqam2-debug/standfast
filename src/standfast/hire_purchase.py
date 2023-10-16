"""Hire-purchase agreements: draft, activate, pay, own.

Lifecycle: ``draft`` (lines and terms editable, schedule previewed)
-> ``active`` (deposit paid in full, units committed in the
availability view) -> ``completed`` (schedule paid, ownership
transfers, units leave owned stock) or ``settled`` (early settlement
with unearned-interest rebate, same transfer). ``defaulted`` is
active-but-in-arrears, marked explicitly; from there the agreement
can be reinstated once arrears clear, settled, or ``repossessed``
(units return to the pool, damaged ones to the damaged pool).
``cancelled`` is draft-only.

Money is integer cents; the schedule arithmetic lives in
:mod:`standfast.hire_purchase_math`. Payments allocate oldest
instalment first and overpayment is refused, never held as credit.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.components import component_row
from standfast.customers import customer_row
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hire_purchase_math import amortisation_schedule, level_payment
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_positive_int

HP_STATUSES = (
    "draft",
    "active",
    "completed",
    "settled",
    "defaulted",
    "repossessed",
    "cancelled",
)
PAYMENT_METHODS = ("cash", "bank", "card", "cheque", "other")
LineSpec = tuple[str, int, int | None]  # sku, quantity, unit price cents or default


def agreement_row(conn: sqlite3.Connection, agreement_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM hp_agreements WHERE id = ?", (agreement_id,))
    if row is None:
        raise NotFoundError(
            f"hire-purchase agreement {agreement_id} does not exist", code="hp_not_found"
        )
    return row


def _lines(conn: sqlite3.Connection, agreement_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT l.*, c.sku AS sku, c.name AS component_name FROM hp_lines l"
        " JOIN components c ON c.id = l.component_id"
        " WHERE l.agreement_id = ? ORDER BY c.sku",
        (agreement_id,),
    )


def _schedule(conn: sqlite3.Connection, agreement_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT * FROM hp_schedule WHERE agreement_id = ? ORDER BY instalment_no",
        (agreement_id,),
    )


def _recompute(conn: sqlite3.Connection, agreement: Row) -> Row:
    """Rebuild totals and schedule from lines; draft only, in-tx."""
    agreement_id = int(agreement["id"])
    lines = _lines(conn, agreement_id)
    cash = sum(int(line["line_total_cents"]) for line in lines)
    deposit = int(agreement["deposit_cents"])
    if deposit > cash:
        raise ValidationError(
            f"deposit ({deposit} cents) exceeds the cash price ({cash} cents)",
            code="hp_deposit_exceeds_price",
        )
    financed = cash - deposit
    term = int(agreement["term_months"])
    rate_bp = int(agreement["interest_rate_bp"])
    schedule = amortisation_schedule(
        financed_cents=financed,
        term_months=term,
        interest_rate_bp=rate_bp,
        start_on=date.fromisoformat(str(agreement["start_on"])),
    )
    total_interest = sum(int(row["interest_cents"]) for row in schedule)
    conn.execute("DELETE FROM hp_schedule WHERE agreement_id = ?", (agreement_id,))
    for row in schedule:
        conn.execute(
            "INSERT INTO hp_schedule (agreement_id, instalment_no, due_on,"
            " amount_cents, principal_cents, interest_cents, balance_after_cents)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                agreement_id,
                row["instalment_no"],
                row["due_on"],
                row["amount_cents"],
                row["principal_cents"],
                row["interest_cents"],
                row["balance_after_cents"],
            ),
        )
    conn.execute(
        "UPDATE hp_agreements SET cash_price_cents = ?, financed_cents = ?,"
        " total_interest_cents = ?, total_payable_cents = ?, instalment_cents = ?"
        " WHERE id = ?",
        (
            cash,
            financed,
            total_interest,
            financed + total_interest,
            level_payment(financed, term, rate_bp),
            agreement_id,
        ),
    )
    return agreement_row(conn, agreement_id)


def _insert_line(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    agreement_id: int,
    spec: LineSpec,
) -> None:
    sku, quantity, unit_price = spec
    component = component_row(conn, sku)
    if component["status"] != "active":
        raise ConflictError(f"component {sku} is retired", code="component_retired")
    require_positive_int(quantity, field="quantity")
    price = int(component["replacement_cost_cents"]) if unit_price is None else unit_price
    require_non_negative_cents(price, field="unit price")
    existing = fetch_one(
        conn,
        "SELECT id FROM hp_lines WHERE agreement_id = ? AND component_id = ?",
        (agreement_id, component["id"]),
    )
    if existing is not None:
        raise ConflictError(
            f"component {sku} is already on this agreement", code="hp_line_duplicate"
        )
    conn.execute(
        "INSERT INTO hp_lines (agreement_id, component_id, quantity,"
        " unit_price_cents, line_total_cents, created_by, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (agreement_id, component["id"], quantity, price, quantity * price, actor, db.now_iso()),
    )


def create_agreement(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    start_on: date,
    term_months: int,
    lines: list[LineSpec],
    deposit_cents: int = 0,
    interest_rate_bp: int = 0,
    notes: str | None = None,
) -> Row:
    """Draft agreement with lines; unit price defaults to replacement cost."""
    actor = require_actor(actor)
    require_non_negative_cents(deposit_cents, field="deposit")
    if not lines:
        raise ValidationError("an agreement needs at least one line", code="hp_lines_empty")
    # Validate schedule terms before touching the database.
    amortisation_schedule(
        financed_cents=0,
        term_months=term_months,
        interest_rate_bp=interest_rate_bp,
        start_on=start_on,
    )
    with db.transaction() as conn:
        customer = customer_row(conn, customer_id)
        if customer["status"] == "closed":
            raise ConflictError(f"customer {customer_id} is closed", code="customer_closed")
        cursor = conn.execute(
            "INSERT INTO hp_agreements (reference, customer_id, start_on,"
            " term_months, deposit_cents, cash_price_cents, interest_rate_bp, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                start_on.isoformat(),
                term_months,
                deposit_cents,
                deposit_cents,  # placeholder cash price; recompute sets the real one
                interest_rate_bp,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        agreement_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "hp_agreements", agreement_id, "HP")
        for spec in lines:
            _insert_line(conn, db, actor=actor, agreement_id=agreement_id, spec=spec)
        agreement = _recompute(conn, agreement_row(conn, agreement_id))
        db.audit(
            conn,
            actor=actor,
            action="hp.create",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={"reference": agreement["reference"], "customer_id": customer_id},
        )
    return get_agreement(db, agreement_id)


def add_line(
    db: Database,
    *,
    actor: str,
    agreement_id: int,
    sku: str,
    quantity: int,
    unit_price_cents: int | None = None,
) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        agreement = agreement_row(conn, agreement_id)
        if agreement["status"] != "draft":
            raise StateError(
                f"lines can only change on a draft agreement (this is {agreement['status']})",
                code="hp_not_draft",
            )
        _insert_line(
            conn, db, actor=actor, agreement_id=agreement_id, spec=(sku, quantity, unit_price_cents)
        )
        _recompute(conn, agreement)
        db.audit(
            conn,
            actor=actor,
            action="hp.line_add",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={"sku": sku, "quantity": quantity},
        )
    return get_agreement(db, agreement_id)


def remove_line(db: Database, *, actor: str, agreement_id: int, sku: str) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        agreement = agreement_row(conn, agreement_id)
        if agreement["status"] != "draft":
            raise StateError(
                f"lines can only change on a draft agreement (this is {agreement['status']})",
                code="hp_not_draft",
            )
        component = component_row(conn, sku)
        cursor = conn.execute(
            "DELETE FROM hp_lines WHERE agreement_id = ? AND component_id = ?",
            (agreement_id, component["id"]),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"component {sku} is not on agreement {agreement_id}", code="hp_line_not_found"
            )
        if not _lines(conn, agreement_id):
            raise ValidationError(
                "an agreement needs at least one line; cancel it instead",
                code="hp_lines_empty",
            )
        _recompute(conn, agreement)
        db.audit(
            conn,
            actor=actor,
            action="hp.line_remove",
            entity_type="hp_agreement",
            entity_id=agreement_id,
            detail={"sku": sku},
        )
    return get_agreement(db, agreement_id)


def derived_balances(conn: sqlite3.Connection, agreement: Row, *, as_of: date) -> Row:
    """Paid/remaining/arrears from schedule and payments, as of a date."""
    agreement_id = int(agreement["id"])
    schedule = _schedule(conn, agreement_id)
    payments = fetch_all(
        conn,
        "SELECT kind, COALESCE(SUM(amount_cents), 0) AS total FROM hp_payments"
        " WHERE agreement_id = ? GROUP BY kind",
        (agreement_id,),
    )
    by_kind = {str(row["kind"]): int(row["total"]) for row in payments}
    arrears = sum(
        int(row["amount_cents"]) - int(row["paid_cents"])
        for row in schedule
        if date.fromisoformat(str(row["due_on"])) <= as_of
    )
    remaining = sum(int(row["amount_cents"]) - int(row["paid_cents"]) for row in schedule)
    next_due = next(
        (row for row in schedule if int(row["paid_cents"]) < int(row["amount_cents"])), None
    )
    return {
        "deposit_paid_cents": by_kind.get("deposit", 0),
        "instalments_paid_cents": by_kind.get("instalment", 0),
        "settlement_paid_cents": by_kind.get("settlement", 0),
        "remaining_cents": remaining,
        "arrears_cents": arrears if agreement["status"] in ("active", "defaulted") else 0,
        "next_due_on": next_due["due_on"] if next_due else None,
        "next_due_cents": (
            int(next_due["amount_cents"]) - int(next_due["paid_cents"]) if next_due else None
        ),
    }


def get_agreement(db: Database, agreement_id: int, *, as_of: date | None = None) -> Row:
    effective = as_of or date.today()
    with db.read() as conn:
        agreement = agreement_row(conn, agreement_id)
        customer = customer_row(conn, int(agreement["customer_id"]))
        return {
            **agreement,
            "customer_name": customer["name"],
            "as_of": effective.isoformat(),
            **derived_balances(conn, agreement, as_of=effective),
            "lines": _lines(conn, agreement_id),
            "schedule": _schedule(conn, agreement_id),
            "payments": fetch_all(
                conn,
                "SELECT * FROM hp_payments WHERE agreement_id = ? ORDER BY paid_on, id",
                (agreement_id,),
            ),
        }


def list_agreements(
    db: Database, *, status: str | None = None, customer_id: int | None = None
) -> list[Row]:
    if status is not None and status not in HP_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(HP_STATUSES)}: {status!r}",
            code="hp_status_invalid",
        )
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT a.*, c.name AS customer_name FROM hp_agreements a"
            " JOIN customers c ON c.id = a.customer_id"
            " WHERE (? IS NULL OR a.status = ?)"
            " AND (? IS NULL OR a.customer_id = ?) ORDER BY a.id",
            (status, status, customer_id, customer_id),
        )
