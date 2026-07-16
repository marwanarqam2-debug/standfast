"""Renewal edge cases: cancelled policy, quote validation, decisions."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_renewals import open_case, quote, seed_policy

from standfast.errors import StateError, ValidationError
from standfast.insurance import cancel_policy
from standfast.renewals import (
    decline_renewal_case,
    lapse_renewal_case,
    open_renewal_case,
)
from standfast.store import Database


def test_cancelled_policy_cannot_open_case(db: Database, actor: str) -> None:
    policy_id = seed_policy(db)
    cancel_policy(db, actor=actor, policy_id=policy_id, reason="cover moved")
    with pytest.raises(StateError) as exc:
        open_renewal_case(db, actor=actor, policy_id=policy_id)
    assert exc.value.code == "renewal_policy_cancelled"


def test_quote_cover_and_excess_validation(db: Database) -> None:
    case = open_case(db)
    with pytest.raises(ValidationError) as exc:
        quote(db, int(case["id"]), cover_limit_cents=0)
    assert exc.value.code == "policy_cover_invalid"
    with pytest.raises(ValidationError) as exc:
        quote(db, int(case["id"]), excess_cents=1_200_000)
    assert exc.value.code == "policy_excess_invalid"


def test_lapse_before_due_refused_then_decline(db: Database) -> None:
    case = open_case(db)
    with pytest.raises(ValidationError) as exc:
        lapse_renewal_case(
            db,
            actor="jo",
            case_id=int(case["id"]),
            reason="no cover",
            decided_on=date(2026, 12, 30),
        )
    assert exc.value.code == "renewal_lapse_early"
    declined = decline_renewal_case(
        db,
        actor="jo",
        case_id=int(case["id"]),
        reason="risk retired",
        decided_on=date(2026, 12, 30),
    )
    assert declined["status"] == "declined"
    with pytest.raises(StateError):
        decline_renewal_case(db, actor="jo", case_id=int(case["id"]), reason="again")
