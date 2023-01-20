from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.contract_reports import (
    accrue_rebate,
    commitment_report,
    contract_spend,
    credit_accrual,
    expiry_report,
    list_accruals,
    rebate_preview,
)
from standfast.contracts import activate_contract, create_contract, set_rebate_tier
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hire_invoicing import create_invoice_from_hire
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.invoicing import issue_invoice
from standfast.store import Database

Q1 = (date(2026, 1, 1), date(2026, 3, 31))


def seed(db: Database, actor: str) -> tuple[int, int, int]:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    contract = create_contract(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        title="Framework",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
        committed_min_spend_cents=100_000,
        committed_min_units=50,
    )
    contract_id = int(contract["id"])
    set_rebate_tier(
        db, actor=actor, contract_id=contract_id, threshold_cents=10_000, rebate_basis_points=200
    )
    set_rebate_tier(
        db, actor=actor, contract_id=contract_id, threshold_cents=50_000, rebate_basis_points=500
    )
    activate_contract(db, actor=actor, contract_id=contract_id)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 16),
        contract_id=contract_id,
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=30)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=int(hire["id"]))
    issue_invoice(db, actor=actor, invoice_id=int(invoice["id"]), issued_on=date(2026, 2, 20))
    return int(customer["id"]), contract_id, int(invoice["id"])


def test_spend_and_commitment(db: Database, actor: str) -> None:
    _customer, contract_id, _invoice = seed(db, actor)
    spend = contract_spend(db, contract_id=contract_id, period_start=Q1[0], period_end=Q1[1])
    # 30 units x 2 weeks x 1000 cents.
    assert spend["gross_spend_cents"] == 60_000
    assert spend["net_spend_cents"] == 60_000
    assert spend["units"] == 30
    assert spend["invoice_count"] == 1
    report = commitment_report(db, contract_id=contract_id, as_of=date(2026, 3, 31))
    assert report["spend_basis_points"] == 6000
    assert report["spend_remaining_cents"] == 40_000
    assert report["units_basis_points"] == 6000
    assert report["pace"] == "ahead"  # 60% of spend in ~25% of the term


def test_rebate_tier_boundaries_and_accrual(db: Database, actor: str) -> None:
    _customer, contract_id, invoice_id = seed(db, actor)
    preview = rebate_preview(db, contract_id=contract_id, period_start=Q1[0], period_end=Q1[1])
    assert preview["tier_threshold_cents"] == 50_000
    assert preview["rebate_cents"] == 3000  # 5% of 60,000
    accrual = accrue_rebate(
        db, actor=actor, contract_id=contract_id, period_start=Q1[0], period_end=Q1[1]
    )
    assert accrual["status"] == "accrued"
    with pytest.raises(ConflictError):
        accrue_rebate(
            db, actor=actor, contract_id=contract_id, period_start=Q1[0], period_end=Q1[1]
        )
    credited = credit_accrual(
        db,
        actor=actor,
        accrual_id=int(accrual["id"]),
        invoice_id=invoice_id,
        issued_on=date(2026, 4, 5),
    )
    assert credited["status"] == "credited"
    assert credited["credit_note_reference"].startswith("CN-")
    with pytest.raises(StateError):
        credit_accrual(
            db,
            actor=actor,
            accrual_id=int(accrual["id"]),
            invoice_id=invoice_id,
            issued_on=date(2026, 4, 6),
        )
    assert len(list_accruals(db, contract_id=contract_id)) == 1
    # Spend now nets the rebate credit note.
    spend = contract_spend(db, contract_id=contract_id, period_start=Q1[0], period_end=Q1[1])
    assert spend["net_spend_cents"] == 57_000


def test_accrual_outside_term_refused(db: Database, actor: str) -> None:
    _customer, contract_id, _invoice = seed(db, actor)
    with pytest.raises(ValidationError):
        accrue_rebate(
            db,
            actor=actor,
            contract_id=contract_id,
            period_start=date(2025, 1, 1),
            period_end=date(2025, 3, 31),
        )


def test_expiry_report(db: Database, actor: str) -> None:
    seed(db, actor)
    assert expiry_report(db, as_of=date(2026, 6, 1), within_days=90) == []
    rows = expiry_report(db, as_of=date(2026, 12, 1), within_days=90)
    assert len(rows) == 1
    assert rows[0]["days_remaining"] == 30
    rows = expiry_report(db, as_of=date(2027, 2, 1), within_days=90)
    assert rows[0]["derived_status"] == "expired"
    assert rows[0]["days_remaining"] == -32


def test_spend_by_month(db: Database, actor: str) -> None:
    from standfast.contract_reports import spend_by_month

    _customer, contract_id, _invoice = seed(db, actor)
    rows = spend_by_month(db, contract_id=contract_id)
    assert len(rows) == 12
    february = next(row for row in rows if row["month"] == "2026-02")
    assert february["net_spend_cents"] == 60_000
    assert sum(int(row["net_spend_cents"]) for row in rows) == 60_000


def test_shortfall_invoice_once_after_term(db: Database, actor: str) -> None:
    from standfast.contract_reports import shortfall_invoice
    from standfast.errors import ConflictError as _Conflict

    _customer, contract_id, _invoice = seed(db, actor)
    with pytest.raises(StateError):  # term not ended
        shortfall_invoice(db, actor=actor, contract_id=contract_id, as_of=date(2026, 12, 31))
    invoice = shortfall_invoice(db, actor=actor, contract_id=contract_id, as_of=date(2027, 1, 15))
    # Committed 100,000, net spend 60,000.
    assert invoice["subtotal_cents"] == 40_000
    assert invoice["contract_id"] == contract_id
    with pytest.raises(_Conflict):
        shortfall_invoice(db, actor=actor, contract_id=contract_id, as_of=date(2027, 1, 16))


def test_rebate_liability_report(db: Database, actor: str) -> None:
    from standfast.contract_reports import rebate_liability_report

    _customer, contract_id, _invoice = seed(db, actor)
    accrue_rebate(
        db,
        actor=actor,
        contract_id=contract_id,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 12, 31),
    )
    report = rebate_liability_report(db)
    assert report["liability_cents"] == 3_000
    assert report["accrual_count"] == 1
    assert report["contracts"][0]["customer_name"]
