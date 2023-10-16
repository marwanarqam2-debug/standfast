"""Early settlement rebate, repossession returning units."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_hp_lifecycle import active

from standfast.components import get_component
from standfast.errors import StateError, ValidationError
from standfast.hire_purchase_lifecycle import (
    mark_defaulted,
    repossess_agreement,
    settle_agreement,
    settlement_quote,
)
from standfast.store import Database


def test_settlement_quote_and_settle(db: Database) -> None:
    agreement = active(db)
    agreement_id = int(agreement["id"])
    quote = settlement_quote(db, agreement_id, as_of=date(2026, 1, 20))
    assert quote["arrears_cents"] == 0
    assert quote["settlement_cents"] == 100_000  # financed principal
    assert quote["rebate_cents"] > 0
    settled = settle_agreement(
        db, actor="sam", agreement_id=agreement_id, settled_on=date(2026, 1, 20)
    )
    assert settled["status"] == "settled"
    assert settled["settlement_cents"] == 100_000
    assert settled["settlement_paid_cents"] == 100_000
    assert get_component(db, "TUBE-48")["stock_total"] == 50
    with pytest.raises(StateError):
        settlement_quote(db, agreement_id, as_of=date(2026, 1, 21))


def test_repossession_returns_units_with_damage(db: Database) -> None:
    agreement = active(db)
    agreement_id = int(agreement["id"])
    with pytest.raises(StateError):  # not defaulted yet
        repossess_agreement(
            db,
            actor="sam",
            agreement_id=agreement_id,
            repossessed_on=date(2026, 3, 20),
            reason="non-payment",
        )
    mark_defaulted(
        db,
        actor="sam",
        agreement_id=agreement_id,
        as_of=date(2026, 3, 20),
        reason="missed payments",
    )
    with pytest.raises(ValidationError):
        repossess_agreement(
            db,
            actor="sam",
            agreement_id=agreement_id,
            repossessed_on=date(2026, 3, 21),
            reason="non-payment",
            damaged={"TUBE-48": 51},
        )
    result = repossess_agreement(
        db,
        actor="sam",
        agreement_id=agreement_id,
        repossessed_on=date(2026, 3, 21),
        reason="non-payment",
        damaged={"TUBE-48": 5},
    )
    assert result["status"] == "repossessed"
    tube = get_component(db, "TUBE-48")
    assert tube["stock_total"] == 100  # units back in owned pool
    assert tube["stock_damaged"] == 5
    assert tube["hp_committed"] == 0
    assert tube["owned_available"] == 95
