"""Applying approved chains; the purchase-order send gate."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.approval_apply import apply_chain
from standfast.approvals import create_chain, decide_step
from standfast.catalogue import create_component, create_customer
from standfast.errors import StateError
from standfast.purchasing import (
    add_purchase_order_line,
    create_purchase_order,
    send_purchase_order,
)
from standfast.settings import set_setting
from standfast.store import Database
from standfast.suppliers import create_supplier

REQ = date(2026, 12, 27)
EXP = date(2027, 1, 10)


def _approved(db: Database, actor: str, **overrides: object) -> dict:
    values: dict[str, object] = {
        "actor": actor,
        "title": "Approval",
        "steps": ["role:manager"],
        "requested_on": REQ,
        "expires_on": EXP,
    }
    values.update(overrides)
    chain = create_chain(db, **values)  # type: ignore[arg-type]
    return decide_step(
        db,
        actor="pat",
        chain_id=int(chain["id"]),
        decision="approve",
        decided_on=REQ,
        as_role="manager",
    )


def test_apply_credit_limit_and_discount(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=100_000)
    customer_id = int(customer["id"])
    chain = _approved(
        db,
        actor,
        subject_kind="credit_limit",
        subject_id=customer_id,
        amount_cents=500_000,
    )
    applied = apply_chain(db, actor=actor, chain_id=int(chain["id"]), applied_on=REQ)
    assert applied["applied_on"] == REQ.isoformat()
    with db.read() as conn:
        row = conn.execute(
            "SELECT credit_limit_cents FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
    assert row[0] == 500_000
    with pytest.raises(StateError) as exc:
        apply_chain(db, actor=actor, chain_id=int(chain["id"]), applied_on=REQ)
    assert exc.value.code == "approval_chain_already_applied"

    chain = _approved(
        db, actor, subject_kind="price_discount", subject_id=customer_id, amount_bp=750
    )
    apply_chain(db, actor=actor, chain_id=int(chain["id"]), applied_on=REQ)
    with db.read() as conn:
        row = conn.execute(
            "SELECT discount_basis_points FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
    assert row[0] == 750


def test_apply_refuses_unapproved(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    chain = create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise",
        steps=["role:manager"],
        requested_on=REQ,
        expires_on=EXP,
        amount_cents=500_000,
    )
    with pytest.raises(StateError) as exc:
        apply_chain(db, actor=actor, chain_id=int(chain["id"]), applied_on=REQ)
    assert exc.value.code == "approval_chain_not_approved"


def _order(db: Database, actor: str, quantity: int = 10) -> dict:
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube")
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    order = create_purchase_order(db, actor=actor, supplier_id=int(supplier["id"]))
    return add_purchase_order_line(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        sku="TUBE-48",
        quantity=quantity,
        unit_price_cents=10_000,
    )


def test_po_gate_disabled_by_default(db: Database, actor: str) -> None:
    order = _order(db, actor)
    sent = send_purchase_order(db, actor=actor, purchase_order_id=int(order["id"]))
    assert sent["status"] == "sent"


def test_po_gate_requires_approved_chain(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="approvals.po_threshold_cents", value=50_000)
    order = _order(db, actor)  # total 100_000
    with pytest.raises(StateError) as exc:
        send_purchase_order(db, actor=actor, purchase_order_id=int(order["id"]))
    assert exc.value.code == "purchase_order_approval_required"
    chain = _approved(db, actor, subject_kind="purchase_order", subject_id=int(order["id"]))
    assert chain["amount_cents"] == 100_000
    sent = send_purchase_order(db, actor=actor, purchase_order_id=int(order["id"]))
    assert sent["status"] == "sent"


def test_po_gate_refuses_stale_approval(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="approvals.po_threshold_cents", value=50_000)
    order = _order(db, actor)
    _approved(db, actor, subject_kind="purchase_order", subject_id=int(order["id"]))
    # growing the order past the approved amount stales the approval
    add_purchase_order_line(
        db,
        actor=actor,
        purchase_order_id=int(order["id"]),
        sku="TUBE-48",
        quantity=1,
        unit_price_cents=10_000,
    )
    with pytest.raises(StateError) as exc:
        send_purchase_order(db, actor=actor, purchase_order_id=int(order["id"]))
    assert exc.value.code == "purchase_order_approval_stale"


def test_po_below_threshold_needs_no_chain(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="approvals.po_threshold_cents", value=200_000)
    order = _order(db, actor)
    sent = send_purchase_order(db, actor=actor, purchase_order_id=int(order["id"]))
    assert sent["status"] == "sent"
