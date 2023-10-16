"""Arrears ageing, default marking and reinstatement."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_hp_lifecycle import active

from standfast.errors import ConflictError, StateError
from standfast.hire_purchase import get_agreement
from standfast.hire_purchase_lifecycle import (
    mark_defaulted,
    record_payment,
    reinstate_agreement,
)
from standfast.store import Database


def test_arrears_and_default_flow(db: Database) -> None:
    agreement = active(db)
    agreement_id = int(agreement["id"])
    # First instalment due 2026-02-15; by 2026-03-20 two are due.
    view = get_agreement(db, agreement_id, as_of=date(2026, 3, 20))
    schedule = view["schedule"]
    assert isinstance(schedule, list)
    assert view["arrears_cents"] == schedule[0]["amount_cents"] + schedule[1]["amount_cents"]
    with pytest.raises(ConflictError):  # grace period not yet exceeded
        mark_defaulted(
            db,
            actor="sam",
            agreement_id=agreement_id,
            as_of=date(2026, 3, 20),
            reason="missed payments",
            grace_days=60,
        )
    agreement = mark_defaulted(
        db,
        actor="sam",
        agreement_id=agreement_id,
        as_of=date(2026, 3, 20),
        reason="missed payments",
    )
    assert agreement["status"] == "defaulted"
    with pytest.raises(ConflictError):  # arrears still outstanding
        reinstate_agreement(db, actor="sam", agreement_id=agreement_id, as_of=date(2026, 3, 20))
    record_payment(
        db,
        actor="sam",
        agreement_id=agreement_id,
        kind="instalment",
        paid_on=date(2026, 3, 20),
        amount_cents=int(view["arrears_cents"]),
    )
    agreement = reinstate_agreement(
        db, actor="sam", agreement_id=agreement_id, as_of=date(2026, 3, 20)
    )
    assert agreement["status"] == "active"
    assert agreement["defaulted_on"] == "2026-03-20"  # last default kept


def test_default_requires_arrears(db: Database) -> None:
    agreement = active(db)
    with pytest.raises(ConflictError) as caught:
        mark_defaulted(
            db,
            actor="sam",
            agreement_id=int(agreement["id"]),
            as_of=date(2026, 1, 20),
            reason="too soon",
        )
    assert caught.value.code == "hp_not_in_arrears"
    with pytest.raises(StateError):
        reinstate_agreement(
            db, actor="sam", agreement_id=int(agreement["id"]), as_of=date(2026, 1, 20)
        )
