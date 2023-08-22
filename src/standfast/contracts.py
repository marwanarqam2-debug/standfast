"""Framework contracts: lifecycle and rebate tiers.

Stored status is draft/active/terminated; *expired* is derived from
the term, so a contract whose end date passes needs no sweep to stop
being live. A contract is live for new business on a date when it is
active and the date falls inside its term -- that one predicate
(:func:`require_live_contract`) is what hire/quote/call-off creation
checks, so the rule cannot drift between entry points.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_range,
    require_non_negative_int,
    require_text,
)

CONTRACT_STATUSES = ("draft", "active", "terminated")


def derived_status(row: Row, as_of: date) -> str:
    if row["status"] == "active" and date.fromisoformat(str(row["ends_on"])) < as_of:
        return "expired"
    return str(row["status"])


def contract_row(conn: sqlite3.Connection, contract_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT c.*, cu.name AS customer_name, pl.name AS price_list_name"
        " FROM contracts c JOIN customers cu ON cu.id = c.customer_id"
        " LEFT JOIN price_lists pl ON pl.id = c.price_list_id WHERE c.id = ?",
        (contract_id,),
    )
    if row is None:
        raise NotFoundError(f"contract {contract_id} does not exist", code="contract_not_found")
    return row


def contract_price_list_id(conn: sqlite3.Connection, contract_id: int | None) -> int | None:
    """The rate-card override a contract imposes, if any."""
    if contract_id is None:
        return None
    contract = contract_row(conn, contract_id)
    return int(contract["price_list_id"]) if contract["price_list_id"] is not None else None


def _enrich(conn: sqlite3.Connection, row: Row, as_of: date) -> Row:
    row = dict(row)
    row["derived_status"] = derived_status(row, as_of)
    row["rebate_tiers"] = fetch_all(
        conn,
        "SELECT * FROM contract_rebate_tiers WHERE contract_id = ? ORDER BY threshold_cents",
        (row["id"],),
    )
    return row


def create_contract(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    title: str,
    starts_on: date,
    ends_on: date,
    committed_min_spend_cents: int = 0,
    committed_min_units: int = 0,
    price_list_id: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="contract title")
    require_date_range(starts_on, ends_on, start_field="start date", end_field="end date")
    require_non_negative_cents(committed_min_spend_cents, field="committed minimum spend")
    require_non_negative_int(committed_min_units, field="committed minimum units")
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if customer["status"] == "closed":
            raise ConflictError(
                f"customer {customer_id} is closed and cannot take a contract",
                code="customer_closed",
            )
        if price_list_id is not None:
            price_list = fetch_one(
                conn, "SELECT id FROM price_lists WHERE id = ?", (price_list_id,)
            )
            if price_list is None:
                raise NotFoundError(
                    f"price list {price_list_id} does not exist", code="price_list_not_found"
                )
        cursor = conn.execute(
            "INSERT INTO contracts (reference, customer_id, title, starts_on, ends_on,"
            " committed_min_spend_cents, committed_min_units, price_list_id, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                clean_title,
                starts_on.isoformat(),
                ends_on.isoformat(),
                committed_min_spend_cents,
                committed_min_units,
                price_list_id,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        contract_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "contracts", contract_id, "FC")
        db.audit(
            conn,
            actor=actor,
            action="contract.create",
            entity_type="contract",
            entity_id=contract_id,
            detail={"reference": reference, "customer_id": customer_id, "title": clean_title},
        )
        return _enrich(conn, contract_row(conn, contract_id), starts_on)


def get_contract(db: Database, contract_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return _enrich(conn, contract_row(conn, contract_id), as_of or date.today())


def list_contracts(
    db: Database,
    *,
    customer_id: int | None = None,
    status: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    if status is not None and status not in (*CONTRACT_STATUSES, "expired"):
        raise ValidationError(
            f"status must be one of {', '.join((*CONTRACT_STATUSES, 'expired'))}",
            code="status_invalid",
        )
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.*, cu.name AS customer_name, pl.name AS price_list_name"
            " FROM contracts c JOIN customers cu ON cu.id = c.customer_id"
            " LEFT JOIN price_lists pl ON pl.id = c.price_list_id"
            " WHERE (? IS NULL OR c.customer_id = ?) ORDER BY c.id",
            (customer_id, customer_id),
        )
        enriched = [_enrich(conn, row, effective) for row in rows]
    if status is not None:
        enriched = [row for row in enriched if row["derived_status"] == status]
    return enriched


def activate_contract(db: Database, *, actor: str, contract_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = contract_row(conn, contract_id)
        if row["status"] != "draft":
            raise StateError(
                f"contract {row['reference']} is {row['status']} and cannot be activated",
                code="contract_transition_invalid",
            )
        conn.execute(
            "UPDATE contracts SET status = 'active', activated_by = ?, activated_at = ?"
            " WHERE id = ?",
            (actor, db.now_iso(), contract_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="contract.activate",
            entity_type="contract",
            entity_id=contract_id,
            detail={"reference": row["reference"]},
        )
        return _enrich(conn, contract_row(conn, contract_id), date.today())


def terminate_contract(db: Database, *, actor: str, contract_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="termination reason")
    with db.transaction() as conn:
        row = contract_row(conn, contract_id)
        if row["status"] == "terminated":
            raise StateError(
                f"contract {row['reference']} is already terminated",
                code="contract_transition_invalid",
            )
        conn.execute(
            "UPDATE contracts SET status = 'terminated', terminated_by = ?,"
            " terminated_at = ?, termination_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, contract_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="contract.terminate",
            entity_type="contract",
            entity_id=contract_id,
            detail={"reference": row["reference"], "reason": clean_reason},
        )
        return _enrich(conn, contract_row(conn, contract_id), date.today())


def set_rebate_tier(
    db: Database,
    *,
    actor: str,
    contract_id: int,
    threshold_cents: int,
    rebate_basis_points: int,
) -> Row:
    """Add or replace the rebate tier at one spend threshold.

    Tiers are editable only while the contract is draft: changing the
    rebate on a live contract would rewrite what accrued spend has
    already earned.
    """
    actor = require_actor(actor)
    require_non_negative_cents(threshold_cents, field="rebate threshold")
    if not 1 <= rebate_basis_points <= 10_000:
        raise ValidationError(
            f"rebate must be 1-10000 basis points: {rebate_basis_points}",
            code="rebate_invalid",
        )
    with db.transaction() as conn:
        row = contract_row(conn, contract_id)
        if row["status"] != "draft":
            raise StateError(
                f"contract {row['reference']} is {row['status']}; rebate tiers "
                "can only change while draft",
                code="contract_tiers_locked",
            )
        conn.execute(
            "INSERT INTO contract_rebate_tiers (contract_id, threshold_cents,"
            " rebate_basis_points, created_by, created_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (contract_id, threshold_cents) DO UPDATE SET"
            " rebate_basis_points = excluded.rebate_basis_points",
            (contract_id, threshold_cents, rebate_basis_points, actor, db.now_iso()),
        )
        db.audit(
            conn,
            actor=actor,
            action="contract.rebate_tier",
            entity_type="contract",
            entity_id=contract_id,
            detail={
                "threshold_cents": threshold_cents,
                "rebate_basis_points": rebate_basis_points,
            },
        )
        return _enrich(conn, contract_row(conn, contract_id), date.today())


def remove_rebate_tier(db: Database, *, actor: str, contract_id: int, threshold_cents: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = contract_row(conn, contract_id)
        if row["status"] != "draft":
            raise StateError(
                f"contract {row['reference']} is {row['status']}; rebate tiers "
                "can only change while draft",
                code="contract_tiers_locked",
            )
        cursor = conn.execute(
            "DELETE FROM contract_rebate_tiers WHERE contract_id = ? AND threshold_cents = ?",
            (contract_id, threshold_cents),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"contract {row['reference']} has no rebate tier at {threshold_cents} cents",
                code="rebate_tier_not_found",
            )
        db.audit(
            conn,
            actor=actor,
            action="contract.rebate_tier_remove",
            entity_type="contract",
            entity_id=contract_id,
            detail={"threshold_cents": threshold_cents},
        )
        return _enrich(conn, contract_row(conn, contract_id), date.today())


def require_live_contract(
    conn: sqlite3.Connection, *, contract_id: int, customer_id: int, on_date: date
) -> Row:
    """The contract must belong to the customer and be live on the date."""
    row = contract_row(conn, contract_id)
    if int(row["customer_id"]) != customer_id:
        raise ValidationError(
            f"contract {row['reference']} belongs to customer {row['customer_id']}, "
            f"not customer {customer_id}",
            code="contract_customer_mismatch",
        )
    status = derived_status(row, on_date)
    if status != "active":
        raise StateError(
            f"contract {row['reference']} is {status} on {on_date.isoformat()} "
            "and cannot take new business",
            code="contract_not_live",
        )
    if on_date < date.fromisoformat(str(row["starts_on"])):
        raise StateError(
            f"contract {row['reference']} starts {row['starts_on']}, after {on_date.isoformat()}",
            code="contract_not_live",
        )
    return row


def renew_contract(
    db: Database,
    *,
    actor: str,
    contract_id: int,
    starts_on: date,
    ends_on: date,
    title: str | None = None,
) -> Row:
    """Clone a contract into a new draft term, tiers included.

    The successor starts draft so terms can be renegotiated before
    activation; the predecessor is untouched (it may still be live
    for the overlap, and its accruals stay its own).
    """
    actor = require_actor(actor)
    require_date_range(starts_on, ends_on, start_field="start date", end_field="end date")
    with db.transaction() as conn:
        source = contract_row(conn, contract_id)
        tiers = fetch_all(
            conn,
            "SELECT * FROM contract_rebate_tiers WHERE contract_id = ? ORDER BY threshold_cents",
            (contract_id,),
        )
        successor = create_contract(
            db,
            actor=actor,
            customer_id=int(source["customer_id"]),
            title=title or str(source["title"]),
            starts_on=starts_on,
            ends_on=ends_on,
            committed_min_spend_cents=int(source["committed_min_spend_cents"]),
            committed_min_units=int(source["committed_min_units"]),
            price_list_id=(
                int(source["price_list_id"]) if source["price_list_id"] is not None else None
            ),
            notes=f"Renewal of {source['reference']}",
        )
        successor_id = int(successor["id"])
        for tier in tiers:
            set_rebate_tier(
                db,
                actor=actor,
                contract_id=successor_id,
                threshold_cents=int(tier["threshold_cents"]),
                rebate_basis_points=int(tier["rebate_basis_points"]),
            )
        db.audit(
            conn,
            actor=actor,
            action="contract.renew",
            entity_type="contract",
            entity_id=successor_id,
            detail={"predecessor_id": contract_id, "predecessor_reference": source["reference"]},
        )
        return _enrich(conn, contract_row(conn, successor_id), starts_on)
