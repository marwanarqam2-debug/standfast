from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.insurance import create_policy, get_policy
from standfast.renewal_reports import (
    renewal_ageing,
    renewal_quote_comparison,
    renewal_summary,
)
from standfast.renewals import (
    accept_renewal_quote,
    add_renewal_quote,
    cancel_renewal_case,
    decline_renewal_case,
    expiring_without_case,
    get_renewal_case,
    lapse_renewal_case,
    list_renewal_cases,
    open_renewal_case,
)
from standfast.store import Database

FROM = date(2026, 1, 1)
TO = date(2026, 12, 31)


def seed_policy(db: Database, actor: str = "sam") -> int:
    policy = create_policy(
        db,
        actor=actor,
        kind="plant",
        insurer="Acme Mutual",
        policy_number="PL-1",
        cover_limit_cents=1_000_000,
        excess_cents=10_000,
        premium_cents=50_000,
        valid_from=FROM,
        valid_to=TO,
    )
    return int(policy["id"])


def open_case(db: Database) -> dict:
    policy_id = seed_policy(db)
    return open_renewal_case(db, actor="sam", policy_id=policy_id, opened_on=date(2026, 11, 1))


def quote(db: Database, case_id: int, **overrides: object) -> dict:
    values: dict[str, object] = {
        "actor": "sam",
        "case_id": case_id,
        "insurer": "Beta Insurance",
        "policy_number": "PL-2",
        "cover_limit_cents": 1_200_000,
        "excess_cents": 15_000,
        "premium_cents": 55_000,
        "valid_from": date(2027, 1, 1),
        "valid_to": date(2027, 12, 31),
        "received_on": date(2026, 11, 15),
    }
    values.update(overrides)
    return add_renewal_quote(db, **values)  # type: ignore[arg-type]


def test_open_case_snapshots_due_date_and_refuses_second_open(db: Database) -> None:
    case = open_case(db)
    assert case["reference"] == "REN-000001"
    assert case["due_on"] == "2026-12-31"
    assert case["days_to_due"] == 60
    assert case["overdue"] is False
    with pytest.raises(ConflictError) as exc:
        open_renewal_case(db, actor="jo", policy_id=int(case["policy_id"]))
    assert exc.value.code == "renewal_case_open"


def test_accept_creates_successor_atomically_segregated(db: Database) -> None:
    case = open_case(db)
    recorded = quote(db, int(case["id"]))
    with pytest.raises(ConflictError) as exc:
        accept_renewal_quote(db, actor="sam", case_id=int(case["id"]), quote_id=int(recorded["id"]))
    assert exc.value.code == "renewal_segregation"
    accepted = accept_renewal_quote(
        db,
        actor="jo",
        case_id=int(case["id"]),
        quote_id=int(recorded["id"]),
        decided_on=date(2026, 12, 1),
    )
    assert accepted["status"] == "accepted"
    assert accepted["successor_reference"] is not None
    successor = get_policy(db, int(accepted["successor_policy_id"]), as_of=date(2027, 6, 1))
    assert successor["insurer"] == "Beta Insurance"
    assert successor["state"] == "active"
    assert successor["premium_cents"] == 55_000
    with pytest.raises(StateError):
        accept_renewal_quote(db, actor="jo", case_id=int(case["id"]), quote_id=int(recorded["id"]))


def test_accept_rolls_back_when_successor_duplicates(db: Database) -> None:
    case = open_case(db)
    # Same insurer/number overlapping the quote window already exists.
    create_policy(
        db,
        actor="sam",
        kind="plant",
        insurer="Beta Insurance",
        policy_number="PL-2",
        cover_limit_cents=900_000,
        valid_from=date(2027, 1, 1),
        valid_to=date(2027, 12, 31),
    )
    recorded = quote(db, int(case["id"]))
    with pytest.raises(ConflictError) as exc:
        accept_renewal_quote(db, actor="jo", case_id=int(case["id"]), quote_id=int(recorded["id"]))
    assert exc.value.code == "policy_duplicate"
    assert get_renewal_case(db, int(case["id"]))["status"] == "open"


def test_quote_must_start_after_expiring_policy(db: Database) -> None:
    case = open_case(db)
    with pytest.raises(ValidationError) as exc:
        quote(db, int(case["id"]), valid_from=date(2026, 12, 31))
    assert exc.value.code == "renewal_quote_overlap"


def test_decline_lapse_cancel_and_lapse_timing(db: Database) -> None:
    case = open_case(db)
    with pytest.raises(ValidationError) as exc:
        lapse_renewal_case(db, actor="jo", case_id=int(case["id"]), reason="forgot", decided_on=TO)
    assert exc.value.code == "renewal_lapse_early"
    lapsed = lapse_renewal_case(
        db,
        actor="jo",
        case_id=int(case["id"]),
        reason="no quotes arrived",
        decided_on=date(2027, 1, 5),
    )
    assert lapsed["status"] == "lapsed"
    second = open_renewal_case(
        db, actor="sam", policy_id=int(case["policy_id"]), opened_on=date(2027, 1, 6)
    )
    declined = decline_renewal_case(
        db, actor="jo", case_id=int(second["id"]), reason="self-insuring"
    )
    assert declined["status"] == "declined"
    third = open_renewal_case(
        db, actor="sam", policy_id=int(case["policy_id"]), opened_on=date(2027, 1, 7)
    )
    cancelled = cancel_renewal_case(
        db, actor="sam", case_id=int(third["id"]), reason="opened in error"
    )
    assert cancelled["status"] == "cancelled"
    assert [row["status"] for row in list_renewal_cases(db)] == [
        "lapsed",
        "declined",
        "cancelled",
    ]


def test_reports_ageing_summary_comparison_and_warnings(db: Database) -> None:
    policy_id = seed_policy(db)
    assert [row["id"] for row in expiring_without_case(db, as_of=date(2026, 11, 1))] == [policy_id]
    case = open_renewal_case(db, actor="sam", policy_id=policy_id, opened_on=date(2026, 11, 1))
    assert expiring_without_case(db, as_of=date(2026, 11, 1)) == []
    recorded = quote(db, int(case["id"]))
    ageing = renewal_ageing(db, as_of=date(2027, 1, 10))
    assert ageing[0]["overdue"] is True
    assert ageing[0]["quote_count"] == 1
    comparison = renewal_quote_comparison(db, int(case["id"]))
    assert comparison["quotes"][0]["premium_delta_cents"] == 5_000
    assert comparison["quotes"][0]["cover_delta_cents"] == 200_000
    assert comparison["quotes"][0]["gap_days"] == 0
    summary = renewal_summary(db, as_of=date(2026, 11, 1))
    assert summary["premium_movement_cents"] is None
    accept_renewal_quote(db, actor="jo", case_id=int(case["id"]), quote_id=int(recorded["id"]))
    summary = renewal_summary(db, as_of=date(2026, 12, 1))
    assert summary["premium_movement_cents"] == 5_000
    assert summary["premium_movement_bp"] == 1000
    assert summary["cases"]["accepted"] == 1
