"""Credit scoring: exact formula cases, snapshots, watchlist."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.components import create_component
from standfast.credit import (
    apply_recommended_limit,
    band_for_score,
    credit_band_distribution,
    credit_history,
    credit_trend,
    credit_watchlist,
    score_customer,
    snapshot_all_customers,
    snapshot_credit,
)
from standfast.customers import get_customer
from standfast.errors import ConflictError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.settings import set_setting
from standfast.store import Database


def _customer(db: Database, actor: str, *, created: str, limit: int = 0) -> int:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=limit)
    with db.transaction() as conn:
        conn.execute("UPDATE customers SET created_at = ? WHERE id = ?", (created, customer["id"]))
    return int(customer["id"])


def _invoice(
    db: Database,
    customer_id: int,
    *,
    reference: str,
    issued: str,
    due: str,
    total: int,
    paid_on: str | None = None,
) -> None:
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO invoices (reference, customer_id, status, issued_on, due_on,"
            " subtotal_cents, total_cents, created_by, created_at)"
            " VALUES (?, ?, 'issued', ?, ?, ?, ?, 'sam', 'now')",
            (reference, customer_id, issued, due, total, total),
        )
        if paid_on is not None:
            conn.execute(
                "INSERT INTO payments (invoice_id, paid_on, amount_cents, created_by, created_at)"
                " VALUES (?, ?, ?, 'sam', 'now')",
                (cursor.lastrowid, paid_on, total),
            )


def test_band_boundaries() -> None:
    assert band_for_score(1000) == "strong"
    assert band_for_score(800) == "strong"
    assert band_for_score(799) == "good"
    assert band_for_score(650) == "good"
    assert band_for_score(649) == "watch"
    assert band_for_score(500) == "watch"
    assert band_for_score(499) == "poor"


def test_perfect_payer_scores_1000(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2025-01-01T00:00:00+00:00", limit=100000)
    for index in range(12):
        _invoice(
            db,
            customer_id,
            reference=f"INV-{index}",
            issued="2026-01-01",
            due="2026-01-31",
            total=10000,
            paid_on="2026-01-31",
        )
    result = score_customer(db, customer_id, as_of=date(2027, 1, 1))
    assert result["timeliness_points"] == 400
    assert result["overdue_points"] == 200
    assert result["utilisation_points"] == 200
    assert result["tenure_points"] == 100
    assert result["volume_points"] == 100
    assert result["score"] == 1000
    assert result["band"] == "strong"
    assert result["average_days_to_pay"] == 30.0
    # No invoicing in the last 180 days: current limit stands.
    assert result["recommended_limit_cents"] == 100000


def test_late_payer_exact_points(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2026-12-01T00:00:00+00:00")
    _invoice(
        db,
        customer_id,
        reference="INV-1",
        issued="2026-12-01",
        due="2026-12-31",
        total=10000,
        paid_on="2027-01-30",
    )
    result = score_customer(db, customer_id, as_of=date(2027, 1, 30))
    assert result["timeliness_points"] == 200  # 30 of 60 late days
    assert result["overdue_points"] == 0
    assert result["utilisation_points"] == 100  # no limit: neutral
    assert result["tenure_points"] == 8  # 60/730 of 100, half-up
    assert result["volume_points"] == 8  # 1/12 of 100, half-up
    assert result["score"] == 316
    assert result["band"] == "poor"
    assert result["recommended_limit_cents"] == 833  # 10000/6 * 1/2


def test_insufficient_history_and_snapshot(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2026-01-01T00:00:00+00:00", limit=5000)
    result = score_customer(db, customer_id, as_of=date(2027, 1, 1))
    assert result["score"] is None
    assert result["band"] == "insufficient_history"
    assert result["recommended_limit_cents"] == 5000
    snapshot = snapshot_credit(db, actor=actor, customer_id=customer_id, as_of=date(2027, 1, 1))
    assert snapshot["band"] == "insufficient_history"
    history = credit_history(db, customer_id)
    assert len(history) == 1 and history[0]["id"] == snapshot["id"]


def test_watchlist_reasons(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2026-12-01T00:00:00+00:00", limit=10000)
    _invoice(
        db,
        customer_id,
        reference="INV-1",
        issued="2026-12-01",
        due="2026-12-31",
        total=9500,
    )
    rows = credit_watchlist(db, as_of=date(2027, 1, 30))
    assert len(rows) == 1
    assert rows[0]["customer_id"] == customer_id
    assert "overdue_now" in rows[0]["reasons"]
    assert "utilisation_over_90_percent" in rows[0]["reasons"]
    assert "score_below_watch" in rows[0]["reasons"]


def test_reserve_advisory_and_block(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2026-12-01T00:00:00+00:00")
    _invoice(
        db,
        customer_id,
        reference="INV-1",
        issued="2026-12-01",
        due="2026-12-31",
        total=10000,
        paid_on="2027-01-30",
    )
    create_component(
        db,
        actor=actor,
        sku="TUBE-3",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=100,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2027, 2, 1),
        expected_end_date=date(2027, 2, 15),
    )
    add_line(db, actor=actor, hire_id=hire["id"], sku="TUBE-3", quantity=2)
    reserved = reserve_hire(db, actor=actor, hire_id=hire["id"])
    assert reserved["status"] == "reserved"
    assert reserved["credit_advisory"]["band"] == "poor"

    set_setting(db, actor=actor, key="credit.block_poor_score", value=1)
    hire2 = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2027, 3, 1),
        expected_end_date=date(2027, 3, 15),
    )
    add_line(db, actor=actor, hire_id=hire2["id"], sku="TUBE-3", quantity=1)
    with pytest.raises(ConflictError) as raised:
        reserve_hire(db, actor=actor, hire_id=hire2["id"])
    assert raised.value.code == "credit_score_poor"


def test_apply_recommended_and_snapshot_all(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2026-12-01T00:00:00+00:00", limit=99999)
    _invoice(
        db,
        customer_id,
        reference="INV-1",
        issued="2026-12-01",
        due="2026-12-31",
        total=10000,
        paid_on="2027-01-30",
    )
    result = apply_recommended_limit(
        db, actor=actor, customer_id=customer_id, as_of=date(2027, 1, 30)
    )
    assert result["applied_limit_cents"] == 833
    snapshots = snapshot_all_customers(db, actor=actor, as_of=date(2027, 1, 30))
    assert len(snapshots) == 1
    trend = credit_trend(db, customer_id)
    assert len(trend) == 2
    assert trend[0]["score_delta"] is None
    assert trend[1]["score_delta"] == 0
    other_id = _customer(db, actor, created="2027-01-01T00:00:00+00:00")
    with pytest.raises(ConflictError) as raised:
        apply_recommended_limit(db, actor=actor, customer_id=other_id, as_of=date(2027, 1, 30))
    assert raised.value.code == "credit_insufficient_history"


def test_credit_band_distribution(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2026-12-01T00:00:00+00:00")
    _invoice(
        db,
        customer_id,
        reference="INV-1",
        issued="2026-12-01",
        due="2026-12-31",
        total=10000,
        paid_on="2027-01-30",
    )
    snapshot_credit(db, actor=actor, customer_id=customer_id, as_of=date(2027, 1, 30))
    other_id = _customer(db, actor, created="2027-01-01T00:00:00+00:00")
    snapshot_credit(db, actor=actor, customer_id=other_id, as_of=date(2027, 1, 30))
    rows = credit_band_distribution(db)
    assert [(row["band"], row["customers"]) for row in rows] == [
        ("poor", 1),
        ("insufficient_history", 1),
    ]


def test_customer_show_includes_latest_snapshot(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor, created="2027-01-01T00:00:00+00:00")
    assert get_customer(db, customer_id)["latest_credit_snapshot"] is None
    snapshot_credit(db, actor=actor, customer_id=customer_id, as_of=date(2027, 1, 1))
    shown = get_customer(db, customer_id)
    assert shown["latest_credit_snapshot"]["band"] == "insufficient_history"
