"""Journal derivation from hire-purchase and depreciation."""

from __future__ import annotations

from datetime import date

from standfast.accounts import install_standard_accounts
from standfast.assets import create_asset, run_depreciation
from standfast.catalogue import create_customer
from standfast.components import create_component
from standfast.hire_purchase import create_agreement
from standfast.hire_purchase_lifecycle import activate_agreement, record_payment
from standfast.journal import list_entries
from standfast.journal_derive import derive_journal
from standfast.store import Database


def test_derive_hp_activation_and_payments(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    customer = create_customer(db, actor="sam", name="Acme")
    create_component(
        db,
        actor="sam",
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=100,
        replacement_cost_cents=1800,
    )
    agreement = create_agreement(
        db,
        actor="sam",
        customer_id=int(customer["id"]),
        start_on=date(2026, 1, 15),
        term_months=12,
        lines=[("TUBE-48", 50, None)],
        deposit_cents=10_000,
        interest_rate_bp=1200,
    )
    agreement_id = int(agreement["id"])
    record_payment(
        db,
        actor="sam",
        agreement_id=agreement_id,
        kind="deposit",
        paid_on=date(2026, 1, 15),
        amount_cents=10_000,
    )
    activate_agreement(db, actor="sam", agreement_id=agreement_id, activated_on=date(2026, 1, 15))
    record_payment(
        db,
        actor="sam",
        agreement_id=agreement_id,
        kind="instalment",
        paid_on=date(2026, 2, 15),
        amount_cents=5_000,
    )
    result = derive_journal(db, actor="sam")
    assert result["posted"] == {"hp_agreement": 1, "hp_payment": 2}
    entries = list_entries(db)
    activation = next(e for e in entries if e["source_type"] == "hp_agreement")
    # Dr receivable (80k financed + interest) + Dr deposits 10k
    # = Cr revenue 90k + Cr interest.
    assert activation["total_cents"] == 90_000 + int(agreement["total_interest_cents"])
    again = derive_journal(db, actor="sam")
    assert again["posted_total"] == 0


def test_derive_depreciation_month_end(db: Database) -> None:
    install_standard_accounts(db, actor="sam")
    create_asset(
        db,
        actor="sam",
        kind="equipment",
        name="Forklift",
        acquired_on=date(2026, 1, 15),
        cost_cents=120_000,
        residual_cents=12_000,
        life_months=12,
    )
    run_depreciation(db, actor="sam", period="2026-02")
    result = derive_journal(db, actor="sam")
    assert result["posted"] == {"depreciation": 1}
    entry = list_entries(db, source_type="depreciation")[0]
    assert entry["entry_date"] == "2026-02-28"
    assert entry["total_cents"] == 9_000
