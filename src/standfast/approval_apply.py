"""Applying approved chains and the purchase-order send gate.

Approval and effect are separate events. A credit-limit or
discount chain changes the customer only when applied, in one
transaction with its audit row, and can be applied exactly
once. A purchase-order chain applies as the recorded unlock;
sending then checks the gate below, which is opt-in through
``approvals.po_threshold_cents`` (0 disables it, the default,
so existing yards see no behaviour change until they set a
threshold). When the gate is on, an order at or above the
threshold needs an approved chain whose snapshotted amount
still covers the order total -- lines added after approval
that grow the total past the approved amount refuse the send
rather than riding on a stale approval.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.approvals import chain_row
from standfast.errors import StateError
from standfast.settings import setting_values
from standfast.store import Database, Row, fetch_one
from standfast.validate import require_actor, require_date_not_before, require_status


def apply_chain(db: Database, *, actor: str, chain_id: int, applied_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        chain = chain_row(conn, chain_id)
        require_status(
            chain,
            ("approved",),
            f"approval chain {chain['reference']} is {chain['status']};"
            " only an approved chain can be applied",
            code="approval_chain_not_approved",
        )
        if chain["applied_on"] is not None:
            raise StateError(
                f"approval chain {chain['reference']} was already applied on {chain['applied_on']}",
                code="approval_chain_already_applied",
            )
        require_date_not_before(
            applied_on,
            chain["decided_on"],
            f"applied {applied_on.isoformat()} before approval {chain['decided_on']}",
            code="approval_applied_before_decision",
        )
        kind = str(chain["subject_kind"])
        subject_id = int(chain["subject_id"])
        detail: Row = {"reference": chain["reference"], "subject_kind": kind}
        if kind == "credit_limit":
            customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (subject_id,))
            assert customer is not None
            detail["old_credit_limit_cents"] = int(customer["credit_limit_cents"])
            detail["new_credit_limit_cents"] = int(chain["amount_cents"])
            conn.execute(
                "UPDATE customers SET credit_limit_cents = ? WHERE id = ?",
                (int(chain["amount_cents"]), subject_id),
            )
        elif kind == "price_discount":
            customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (subject_id,))
            assert customer is not None
            detail["old_discount_basis_points"] = int(customer["discount_basis_points"])
            detail["new_discount_basis_points"] = int(chain["amount_bp"])
            conn.execute(
                "UPDATE customers SET discount_basis_points = ? WHERE id = ?",
                (int(chain["amount_bp"]), subject_id),
            )
        else:
            order = fetch_one(conn, "SELECT * FROM purchase_orders WHERE id = ?", (subject_id,))
            assert order is not None
            detail["order_total_cents"] = int(order["total_cents"])
            detail["approved_amount_cents"] = int(chain["amount_cents"])
        conn.execute(
            "UPDATE approval_chains SET applied_by = ?, applied_on = ? WHERE id = ?",
            (actor, applied_on.isoformat(), chain_id),
        )
        db.audit(conn, actor, "approval.apply", "approval_chain", chain_id, detail)
        return chain_row(conn, chain_id)


def require_po_approval(conn: sqlite3.Connection, order: Row) -> None:
    """Refuse sending an order the approval gate covers, unapproved.

    Called inside the send transaction so the check and the send
    are atomic. The threshold is read in the same transaction.
    """
    threshold = int(setting_values(conn, ("approvals.po_threshold_cents",))["po_threshold_cents"])
    total = int(order["total_cents"])
    if threshold <= 0 or total < threshold:
        return
    chain = fetch_one(
        conn,
        "SELECT * FROM approval_chains WHERE subject_kind = 'purchase_order'"
        " AND subject_id = ? AND status = 'approved'"
        " ORDER BY id DESC LIMIT 1",
        (int(order["id"]),),
    )
    if chain is None:
        raise StateError(
            f"purchase order {order['reference']} totals {total} cents, at or above"
            f" the approval threshold {threshold}; an approved approval chain"
            " is required before sending",
            code="purchase_order_approval_required",
        )
    if int(chain["amount_cents"]) < total:
        raise StateError(
            f"purchase order {order['reference']} totals {total} cents but chain"
            f" {chain['reference']} approved {chain['amount_cents']} cents;"
            " the order grew after approval and needs a fresh chain",
            code="purchase_order_approval_stale",
        )
