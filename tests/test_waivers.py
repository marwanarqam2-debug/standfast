"""Damage waivers: premium exactness, claim caps, income report."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hires import create_hire
from standfast.store import Database
from standfast.waiver_claims import claim_split, record_claim, waiver_income_report
from standfast.waivers import (
    archive_product,
    attach_waiver,
    cancel_waiver,
    create_product,
    get_waiver,
    premium_cents,
)

NOW = "2026-12-26T00:00:00+00:00"
START = date(2027, 1, 4)


def _hire_with_value(db: Database, actor: str) -> int:
    """Hire worth exactly 100_000 cents: 10 x 5000c/week x 2 weeks."""
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=START,
        expected_end_date=date(2027, 1, 18),
    )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO components (sku, name, category, stock_total, created_at)"
            " VALUES ('TUBE-1', 'Tube', 'tube', 100, ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO hire_lines (hire_id, component_id, quantity, weekly_rate_cents)"
            " VALUES (?, 1, 10, 5000)",
            (int(hire["id"]),),
        )
    return int(hire["id"])


def _product(db: Database, actor: str, **overrides: object) -> dict:
    values: dict[str, object] = {
        "code": "STD",
        "name": "Standard waiver",
        "rate_bp": 500,
        "excess_cents": 10000,
        "cap_cents": 30000,
        "aggregate_cap_cents": 40000,
    }
    values.update(overrides)
    return create_product(db, actor=actor, **values)  # type: ignore[arg-type]


def test_premium_exact_half_up() -> None:
    assert premium_cents(100000, 500) == 5000
    assert premium_cents(99999, 333) == 3330  # 3329.9667 -> 3330
    assert premium_cents(50, 100) == 1  # exactly half a cent rounds up
    assert premium_cents(0, 500) == 0


def test_claim_split_caps_exact() -> None:
    # excess first, then per-claim cap
    assert claim_split(
        damage_cents=50000,
        excess_cents=10000,
        cap_cents=30000,
        aggregate_remaining_cents=40000,
    ) == (10000, 30000, 10000)
    # aggregate remaining binds below per-claim cap
    assert claim_split(
        damage_cents=50000,
        excess_cents=10000,
        cap_cents=30000,
        aggregate_remaining_cents=12000,
    ) == (10000, 12000, 28000)
    # damage inside excess: waiver pays nothing, stated not hidden
    assert claim_split(
        damage_cents=8000,
        excess_cents=10000,
        cap_cents=None,
        aggregate_remaining_cents=None,
    ) == (8000, 0, 0)
    # uncapped cover absorbs everything above excess
    assert claim_split(
        damage_cents=90000,
        excess_cents=10000,
        cap_cents=None,
        aggregate_remaining_cents=None,
    ) == (10000, 80000, 0)


def test_attach_snapshots_and_claims(db: Database, actor: str) -> None:
    hire_id = _hire_with_value(db, actor)
    product = _product(db, actor)
    waiver = attach_waiver(
        db, actor=actor, hire_id=hire_id, product_id=int(product["id"]), attached_on=START
    )
    assert waiver["reference"] == "WVR-000001"
    assert waiver["hire_value_cents"] == 100000
    assert waiver["premium_cents"] == 5000
    with pytest.raises(ConflictError):
        attach_waiver(
            db,
            actor=actor,
            hire_id=hire_id,
            product_id=int(product["id"]),
            attached_on=START,
        )
    first = record_claim(
        db,
        actor=actor,
        waiver_id=int(waiver["id"]),
        claim_on=date(2027, 1, 10),
        damage_cents=50000,
        description="bent tubes",
    )
    assert (first["excess_applied_cents"], first["offset_cents"], first["customer_pays_cents"]) == (
        10000,
        30000,
        10000,
    )
    second = record_claim(
        db,
        actor=actor,
        waiver_id=int(waiver["id"]),
        claim_on=date(2027, 1, 12),
        damage_cents=50000,
        description="more bent tubes",
    )
    # aggregate 40000 - 30000 already offset = 10000 remaining
    assert second["offset_cents"] == 10000
    assert second["customer_pays_cents"] == 30000
    detail = get_waiver(db, int(waiver["id"]))
    assert detail["offset_total_cents"] == 40000
    assert detail["aggregate_remaining_cents"] == 0
    with pytest.raises(StateError):
        cancel_waiver(
            db,
            actor=actor,
            waiver_id=int(waiver["id"]),
            cancelled_on=date(2027, 1, 13),
            reason="changed mind",
        )


def test_product_validation_and_archive(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        _product(db, actor, rate_bp=10001)
    with pytest.raises(ValidationError):
        _product(db, actor, cap_cents=5000, aggregate_cap_cents=4000)
    product = _product(db, actor)
    with pytest.raises(ConflictError):
        _product(db, actor)
    archive_product(db, actor=actor, product_id=int(product["id"]))
    hire_id = _hire_with_value(db, actor)
    with pytest.raises(StateError):
        attach_waiver(
            db,
            actor=actor,
            hire_id=hire_id,
            product_id=int(product["id"]),
            attached_on=START,
        )


def test_income_report_exact(db: Database, actor: str) -> None:
    hire_id = _hire_with_value(db, actor)
    product = _product(db, actor)
    waiver = attach_waiver(
        db, actor=actor, hire_id=hire_id, product_id=int(product["id"]), attached_on=START
    )
    record_claim(
        db,
        actor=actor,
        waiver_id=int(waiver["id"]),
        claim_on=date(2027, 1, 10),
        damage_cents=20000,
        description="boards split",
    )
    report = waiver_income_report(db)
    row = report["products"][0]
    assert row["premium_cents"] == 5000
    assert row["offset_cents"] == 10000
    assert row["net_cents"] == -5000
    assert row["loss_ratio_bp"] == 20000
    assert report["totals"]["net_cents"] == -5000
    empty = waiver_income_report(db, date_from=date(2028, 1, 1))
    assert empty["products"][0]["loss_ratio_bp"] is None


def test_waiver_journal_derivation(db: Database, actor: str) -> None:
    from standfast.accounts import install_standard_accounts
    from standfast.journal import list_entries
    from standfast.journal_derive import derive_journal

    install_standard_accounts(db, actor=actor)
    hire_id = _hire_with_value(db, actor)
    product = _product(db, actor)
    waiver = attach_waiver(
        db, actor=actor, hire_id=hire_id, product_id=int(product["id"]), attached_on=START
    )
    record_claim(
        db,
        actor=actor,
        waiver_id=int(waiver["id"]),
        claim_on=date(2027, 1, 10),
        damage_cents=20000,
        description="boards split",
    )
    result = derive_journal(db, actor=actor)
    assert result["posted"] == {"waiver_premium": 1, "waiver_claim": 1}
    entries = list_entries(db)
    assert [entry["total_cents"] for entry in entries] == [5000, 10000]
    again = derive_journal(db, actor=actor)
    assert again["posted_total"] == 0


def test_waiver_document(db: Database, actor: str) -> None:
    from standfast.documents.core import render_document
    from standfast.documents.waiver import waiver_document

    hire_id = _hire_with_value(db, actor)
    product = _product(db, actor)
    waiver = attach_waiver(
        db, actor=actor, hire_id=hire_id, product_id=int(product["id"]), attached_on=START
    )
    document = waiver_document(db, int(waiver["id"]))
    assert document["kind"] == "waiver"
    text = render_document(document, format="text")
    assert "WVR-000001" in text
    assert "50.00" in text  # premium 5000 cents


def test_waiver_exposure_report(db: Database, actor: str) -> None:
    from standfast.waiver_claims import waiver_exposure_report

    hire_id = _hire_with_value(db, actor)
    product = _product(db, actor)
    waiver = attach_waiver(
        db, actor=actor, hire_id=hire_id, product_id=int(product["id"]), attached_on=START
    )
    record_claim(
        db,
        actor=actor,
        waiver_id=int(waiver["id"]),
        claim_on=date(2027, 1, 10),
        damage_cents=20000,
        description="boards split",
    )
    report = waiver_exposure_report(db)
    row = report["customers"][0]
    assert row["active_waivers"] == 1
    assert row["capped_remaining_cents"] == 30000
    assert row["remaining_cents"] == 30000
