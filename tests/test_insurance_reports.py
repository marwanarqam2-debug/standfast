"""Insurance reports: expiry, cover adequacy, claims ratio."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.hires import add_line, create_hire
from standfast.insurance import create_policy, renew_policy
from standfast.insurance_claims import notify_claim, settle_claim
from standfast.insurance_reports import (
    claims_ratio_report,
    cover_check,
    expired_policies,
    hire_cover_check,
    policy_expiry_report,
)
from standfast.store import Database


def _policy(db: Database, actor: str, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "kind": "plant",
        "insurer": "Acme Mutual",
        "policy_number": "PN-1",
        "cover_limit_cents": 100_000,
        "excess_cents": 5_000,
        "premium_cents": 40_000,
        "valid_from": date(2026, 1, 1),
        "valid_to": date(2026, 12, 31),
    }
    kwargs.update(overrides)
    return create_policy(db, **kwargs)


def test_expiry_report_and_lapsed_kind(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    assert policy_expiry_report(db, as_of=date(2026, 12, 15), within_days=30)
    assert policy_expiry_report(db, as_of=date(2026, 6, 1), within_days=30) == []
    lapsed = expired_policies(db, as_of=date(2027, 1, 15))
    assert [row["id"] for row in lapsed] == [policy["id"]]
    renew_policy(
        db,
        actor=actor,
        policy_id=policy["id"],
        valid_from=date(2027, 1, 1),
        valid_to=date(2027, 12, 31),
    )
    assert expired_policies(db, as_of=date(2027, 1, 15)) == []


def test_cover_check_boundaries(db: Database, actor: str) -> None:
    _policy(db, actor)
    at_limit = cover_check(db, kind="plant", value_cents=100_000, as_of=date(2026, 6, 1))
    assert at_limit["covered"] is True and at_limit["shortfall_cents"] == 0
    over = cover_check(db, kind="plant", value_cents=100_001, as_of=date(2026, 6, 1))
    assert over["covered"] is False and over["shortfall_cents"] == 1
    none = cover_check(db, kind="vehicle", value_cents=1, as_of=date(2026, 6, 1))
    assert none["covered"] is False and none["policy_reference"] is None
    after = cover_check(db, kind="plant", value_cents=1, as_of=date(2027, 1, 1))
    assert after["covered"] is False


def test_hire_cover_check_values_kit_out(db: Database, actor: str) -> None:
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
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=10)
    result = hire_cover_check(db, hire_id=int(hire["id"]), as_of=date(2026, 1, 10))
    assert result["value_cents"] == 50_000
    assert result["covered"] is True


def test_claims_ratio(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    claim = notify_claim(
        db,
        actor=actor,
        policy_id=policy["id"],
        occurred_on=date(2026, 3, 1),
        notified_on=date(2026, 3, 4),
        description="damage",
        amount_claimed_cents=25_000,
    )
    settle_claim(
        db,
        actor=actor,
        claim_id=claim["id"],
        settled_on=date(2026, 4, 1),
        amount_settled_cents=20_000,
    )
    rows = claims_ratio_report(db, year=2026)
    assert len(rows) == 1
    row = rows[0]
    assert row["premium_cents"] == 40_000
    assert row["settled_cents"] == 20_000
    assert row["excess_cents"] == 5_000
    assert row["claims_ratio_basis_points"] == 5_000
    assert claims_ratio_report(db, year=2025) == []


def test_board_and_doctor_warn_on_lapsed_cover(db: Database, actor: str) -> None:
    from datetime import timedelta

    from standfast.board import day_board
    from standfast.doctor import doctor_report
    from standfast.insurance import renew_policy

    today = date.today()
    policy = create_policy(
        db,
        actor=actor,
        kind="plant",
        insurer="Acme Mutual",
        policy_number="PN-OLD",
        cover_limit_cents=100_000,
        valid_from=today - timedelta(days=400),
        valid_to=today - timedelta(days=10),
    )
    board = day_board(db, on_date=today)
    assert board["counts"]["policies_expiring"] == 1
    assert board["policies_expiring"][0]["state"] == "expired"
    report = doctor_report(db)
    check = next(c for c in report["checks"] if c["name"] == "insurance_cover_current")
    assert check["problems"] == 1
    renew_policy(
        db,
        actor=actor,
        policy_id=policy["id"],
        valid_from=today - timedelta(days=9),
        valid_to=today + timedelta(days=355),
    )
    report = doctor_report(db)
    check = next(c for c in report["checks"] if c["name"] == "insurance_cover_current")
    assert check["problems"] == 0


def test_board_shows_cross_hire_and_subcontractor_warnings(db: Database, actor: str) -> None:
    from standfast.board import day_board
    from standfast.catalogue import create_component
    from standfast.cross_hire import create_cross_hire, receive_cross_hire
    from standfast.subcontractors import create_subcontractor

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
    receive_cross_hire(
        db,
        actor=actor,
        order_id=int(order["id"]),
        quantity=4,
        received_on=date(2026, 2, 2),
    )
    create_subcontractor(
        db,
        actor=actor,
        name="Acme Scaffolds",
        trade="erect",
        insurance_expires_on=date(2026, 3, 1),
    )
    board = day_board(db, on_date=date(2026, 2, 20))
    assert board["counts"]["cross_hire_overdue"] == 1
    assert board["counts"]["subcontractor_expiry"] == 1
