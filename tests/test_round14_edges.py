"""Round 14 edge cases: list filters, not-found, invalid inputs.

The happy paths live in the per-subsystem tests; these pin the
refusals and filtered listings a yard hits when records are missing,
cancelled, or queried narrowly.
"""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_subcontractor_work import seed

from standfast.catalogue import create_component, create_customer
from standfast.components import set_component_status
from standfast.cross_hire import create_cross_hire, list_cross_hire
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.hires import create_hire, reserve_hire
from standfast.insurance import cancel_policy, create_policy
from standfast.insurance_claims import (
    get_claim,
    list_claims,
    notify_claim,
    settle_claim,
)
from standfast.insurance_reports import (
    claims_ratio_report,
    hire_cover_check,
    job_cover_check,
    policy_cover_on,
    policy_expiry_report,
)
from standfast.jobs import schedule_job
from standfast.store import Database
from standfast.subcontractor_invoices import get_invoice, list_invoices, receive_invoice
from standfast.subcontractor_work import (
    cancel_work_order,
    get_work_order,
    issue_work_order,
    list_work_orders,
)
from standfast.subcontractors import (
    create_subcontractor,
    get_subcontractor,
    list_subcontractors,
    update_subcontractor,
)


def _policy(db: Database, actor: str, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "kind": "plant",
        "insurer": "Acme Mutual",
        "policy_number": "PN-1",
        "cover_limit_cents": 100_000,
        "excess_cents": 5_000,
        "premium_cents": 0,
        "valid_from": date(2026, 1, 1),
        "valid_to": date(2026, 12, 31),
    }
    kwargs.update(overrides)
    return create_policy(db, **kwargs)


def test_insurance_report_edges(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    cancelled = _policy(db, actor, policy_number="PN-2", kind="vehicle")
    cancel_policy(db, actor=actor, policy_id=int(cancelled["id"]), reason="sold")
    # Cancelled policies never appear in the expiry report.
    rows = policy_expiry_report(db, as_of=date(2026, 12, 15), within_days=30)
    assert [row["id"] for row in rows] == [policy["id"]]
    assert policy_cover_on(db, kind="plant", on_date=date(2026, 6, 1))["id"] == policy["id"]
    assert policy_cover_on(db, kind="plant", on_date=date(2027, 6, 1)) is None
    with pytest.raises(NotFoundError):
        hire_cover_check(db, hire_id=999, as_of=date(2026, 6, 1))
    with pytest.raises(NotFoundError):
        job_cover_check(db, job_id=999, as_of=date(2026, 6, 1))
    with pytest.raises(ValidationError):
        claims_ratio_report(db, year=1999)
    # Settled claim against a zero-premium policy: ratio is null.
    claim = notify_claim(
        db,
        actor=actor,
        policy_id=int(policy["id"]),
        occurred_on=date(2026, 3, 1),
        notified_on=date(2026, 3, 2),
        description="bent standards",
        amount_claimed_cents=20_000,
    )
    settle_claim(
        db,
        actor=actor,
        claim_id=int(claim["id"]),
        amount_settled_cents=15_000,
        settled_on=date(2026, 3, 10),
    )
    report = claims_ratio_report(db, year=2026)
    plant = next(row for row in report if row["kind"] == "plant")
    assert plant["premium_cents"] == 0
    assert plant["claims_ratio_basis_points"] is None
    assert plant["settled_cents"] == 15_000


def test_job_cover_with_and_without_hire(db: Database, actor: str) -> None:
    _policy(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=50,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 16),
    )
    from standfast.hires import add_line

    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=10)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    job = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=date(2026, 2, 9),
        start_time="09:00",
        end_time="10:00",
        hire_id=int(hire["id"]),
    )
    covered = job_cover_check(db, job_id=int(job["id"]), as_of=date(2026, 2, 9))
    assert covered["hire_id"] == hire["id"]
    assert covered["value_cents"] == 50_000
    assert covered["covered"] is True
    bare = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 2, 10),
        start_time="09:00",
        end_time="10:00",
        customer_id=int(customer["id"]),
    )
    uncovered = job_cover_check(db, job_id=int(bare["id"]), as_of=date(2026, 2, 10))
    assert uncovered["covered"] is None
    assert uncovered["hire_id"] is None


def test_claim_edges(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    with pytest.raises(NotFoundError):
        get_claim(db, 999)
    with pytest.raises(ValidationError):
        notify_claim(
            db,
            actor=actor,
            policy_id=int(policy["id"]),
            occurred_on=date(2026, 3, 1),
            notified_on=date(2026, 3, 2),
            description="nothing",
            amount_claimed_cents=0,
        )
    with pytest.raises(NotFoundError):
        notify_claim(
            db,
            actor=actor,
            policy_id=int(policy["id"]),
            occurred_on=date(2026, 3, 1),
            notified_on=date(2026, 3, 2),
            description="ghost hire",
            amount_claimed_cents=1000,
            hire_id=999,
        )
    claim = notify_claim(
        db,
        actor=actor,
        policy_id=int(policy["id"]),
        occurred_on=date(2026, 3, 1),
        notified_on=date(2026, 3, 2),
        description="bent",
        amount_claimed_cents=20_000,
    )
    assert [row["id"] for row in list_claims(db, status="notified")] == [claim["id"]]
    assert list_claims(db, status="settled") == []
    assert [row["id"] for row in list_claims(db, policy_id=int(policy["id"]))] == [claim["id"]]
    with pytest.raises(ValidationError):
        settle_claim(
            db,
            actor=actor,
            claim_id=int(claim["id"]),
            amount_settled_cents=1000,
            excess_applied_cents=-1,
            settled_on=date(2026, 3, 10),
        )


def test_subcontractor_edges(db: Database, actor: str) -> None:
    firm = create_subcontractor(
        db,
        actor=actor,
        name="Acme Scaffolds",
        trade="erect",
        insurance_expires_on=date(2027, 1, 1),
    )
    create_subcontractor(db, actor=actor, name="Beta Access", trade="dismantle")
    assert [row["name"] for row in list_subcontractors(db, trade="erect")] == ["Acme Scaffolds"]
    assert len(list_subcontractors(db, status="active")) == 2
    updated = update_subcontractor(
        db,
        actor=actor,
        subcontractor_id=int(firm["id"]),
        day_rate_cents=25_000,
        certification="CISRS",
        certification_expires_on=date(2028, 1, 1),
        email="ops@acme.example",
        phone="01234 567890",
        insurance_expires_on=date(2027, 6, 1),
    )
    assert updated["day_rate_cents"] == 25_000
    assert updated["certification"] == "CISRS"
    with pytest.raises(NotFoundError):
        get_subcontractor(db, 999)
    with pytest.raises(NotFoundError):
        get_work_order(db, 999)
    with pytest.raises(NotFoundError):
        get_invoice(db, 999)


def test_work_order_and_invoice_edges(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="erect",
        agreed_price_cents=150_000,
        scheduled_date=date(2026, 2, 3),
        hire_id=hire_id,
    )
    assert [row["id"] for row in list_work_orders(db, status="issued")] == [order["id"]]
    assert [row["id"] for row in list_work_orders(db, subcontractor_id=sub_id)] == [order["id"]]
    with pytest.raises(ValidationError):
        receive_invoice(
            db,
            actor=actor,
            work_order_id=int(order["id"]),
            their_reference="INV-1",
            amount_cents=0,
            received_on=date(2026, 2, 10),
            due_on=date(2026, 3, 12),
        )
    with pytest.raises(ValidationError):
        receive_invoice(
            db,
            actor=actor,
            work_order_id=int(order["id"]),
            their_reference="INV-1",
            amount_cents=1000,
            received_on=date(2026, 2, 10),
            due_on=date(2026, 2, 9),
        )
    invoice = receive_invoice(
        db,
        actor=actor,
        work_order_id=int(order["id"]),
        their_reference="INV-1",
        amount_cents=150_000,
        received_on=date(2026, 2, 10),
        due_on=date(2026, 3, 12),
    )
    assert [row["id"] for row in list_invoices(db, status="received")] == [invoice["id"]]
    assert [row["id"] for row in list_invoices(db, subcontractor_id=sub_id)] == [invoice["id"]]
    cancelled = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="extra",
        agreed_price_cents=10_000,
        scheduled_date=date(2026, 2, 4),
        hire_id=hire_id,
    )
    cancel_work_order(db, actor=actor, work_order_id=int(cancelled["id"]), reason="not needed")
    with pytest.raises(StateError):
        receive_invoice(
            db,
            actor=actor,
            work_order_id=int(cancelled["id"]),
            their_reference="INV-2",
            amount_cents=10_000,
            received_on=date(2026, 2, 10),
            due_on=date(2026, 3, 12),
        )


def test_cross_hire_edges(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=5,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    with pytest.raises(NotFoundError):
        create_cross_hire(
            db,
            actor=actor,
            supplier_name="Rival",
            sku="NOPE-1",
            quantity=1,
            weekly_rate_cents=600,
            period_from=date(2026, 2, 2),
            period_to=date(2026, 2, 16),
        )
    with pytest.raises(NotFoundError):
        create_cross_hire(
            db,
            actor=actor,
            supplier_name="Rival",
            sku="TUBE-48",
            quantity=1,
            weekly_rate_cents=600,
            period_from=date(2026, 2, 2),
            period_to=date(2026, 2, 16),
            hire_id=999,
        )
    order = create_cross_hire(
        db,
        actor=actor,
        supplier_name="Rival",
        sku="TUBE-48",
        quantity=4,
        weekly_rate_cents=600,
        period_from=date(2026, 2, 2),
        period_to=date(2026, 2, 16),
    )
    assert [row["id"] for row in list_cross_hire(db, status="ordered")] == [order["id"]]
    assert [row["id"] for row in list_cross_hire(db, sku="TUBE-48")] == [order["id"]]
    assert list_cross_hire(db, sku="BOARD-1") == []
    set_component_status(db, actor=actor, sku="TUBE-48", status="retired")
    with pytest.raises(StateError):
        create_cross_hire(
            db,
            actor=actor,
            supplier_name="Rival",
            sku="TUBE-48",
            quantity=1,
            weekly_rate_cents=600,
            period_from=date(2026, 2, 2),
            period_to=date(2026, 2, 16),
        )
