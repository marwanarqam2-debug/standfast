"""Round-18 boundary and refusal paths."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from tests.test_gate import seed_yard
from tests.test_hire_purchase import draft, seed
from tests.test_hp_lifecycle import active
from tests.test_waste import seed_streams

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.gate import get_movement, list_movements, record_entry, record_exit
from standfast.gate_reports import gate_summary, overstay_report
from standfast.hire_purchase import add_line, list_agreements
from standfast.hire_purchase_lifecycle import (
    activate_agreement,
    mark_defaulted,
    record_payment,
    settle_agreement,
    settlement_quote,
)
from standfast.hire_purchase_reports import due_report
from standfast.store import Database
from standfast.waste import (
    get_consignment,
    list_streams,
    record_consignment,
    set_stream_status,
)


def test_hp_payment_refusals(db: Database) -> None:
    agreement = draft(db, seed(db))
    agreement_id = int(agreement["id"])
    with pytest.raises(ConflictError):  # deposit overpayment
        record_payment(
            db,
            actor="sam",
            agreement_id=agreement_id,
            kind="deposit",
            paid_on=date(2026, 1, 15),
            amount_cents=10_001,
        )
    with pytest.raises(StateError):  # instalment on a draft
        record_payment(
            db,
            actor="sam",
            agreement_id=agreement_id,
            kind="instalment",
            paid_on=date(2026, 2, 15),
            amount_cents=100,
        )
    with pytest.raises(ValidationError):  # non-positive
        record_payment(
            db,
            actor="sam",
            agreement_id=agreement_id,
            kind="deposit",
            paid_on=date(2026, 1, 15),
            amount_cents=0,
        )
    with pytest.raises(ValidationError):  # unknown method
        record_payment(
            db,
            actor="sam",
            agreement_id=agreement_id,
            kind="deposit",
            paid_on=date(2026, 1, 15),
            amount_cents=100,
            method="barter",
        )


def test_hp_state_refusals(db: Database) -> None:
    agreement = active(db)
    agreement_id = int(agreement["id"])
    with pytest.raises(StateError):  # add line after activation
        add_line(db, actor="sam", agreement_id=agreement_id, sku="BOARD-225", quantity=1)
    with pytest.raises(StateError):  # activate twice
        activate_agreement(
            db, actor="sam", agreement_id=agreement_id, activated_on=date(2026, 1, 16)
        )
    with pytest.raises(ValidationError):  # payment before start
        record_payment(
            db,
            actor="sam",
            agreement_id=agreement_id,
            kind="instalment",
            paid_on=date(2026, 1, 1),
            amount_cents=100,
        )
    with pytest.raises(ValidationError):  # negative grace
        mark_defaulted(
            db,
            actor="sam",
            agreement_id=agreement_id,
            as_of=date(2026, 3, 1),
            reason="x",
            grace_days=-1,
        )
    with pytest.raises(ValidationError):
        due_report(db, as_of=date(2026, 1, 1), within_days=-1)
    assert list_agreements(db, customer_id=int(agreement["customer_id"]))


def test_settle_after_all_due_is_completion(db: Database) -> None:
    agreement = active(db)
    settled = settle_agreement(
        db, actor="sam", agreement_id=int(agreement["id"]), settled_on=date(2027, 6, 1)
    )
    assert settled["status"] == "completed"
    assert settled["rebate_cents"] is None
    with pytest.raises(StateError):
        settlement_quote(db, int(agreement["id"]), as_of=date(2027, 6, 2))


def test_waste_refusals(db: Database) -> None:
    seed_streams(db)
    set_stream_status(db, actor="sam", code="TIMBER-OFFCUTS", status="retired")
    with pytest.raises(ConflictError):
        record_consignment(
            db,
            actor="sam",
            stream_code="TIMBER-OFFCUTS",
            carrier_name="GreenHaul",
            destination="City Recycling",
            destination_type="recycling",
            weight_grams=1000,
            consigned_on=date(2026, 2, 1),
        )
    with pytest.raises(NotFoundError):
        get_consignment(db, 99)
    with pytest.raises(NotFoundError):
        record_consignment(
            db,
            actor="sam",
            stream_code="CONTAMINATED-SOIL",
            carrier_name="HazCo",
            destination="Plant",
            destination_type="treatment",
            weight_grams=1000,
            consigned_on=date(2026, 2, 1),
            carrier_licence="L1",
            transfer_note_ref="TN-1",
            yard_id=99,
        )
    assert len(list_streams(db, status="retired")) == 1


def test_gate_refusals_and_reports(db: Database) -> None:
    yard_id = seed_yard(db)
    with pytest.raises(ValidationError):  # visitor with fleet vehicle
        record_entry(
            db,
            actor="sam",
            yard_id=yard_id,
            kind="visitor",
            subject_name="Jo",
            entered_at=datetime(2026, 2, 1, 9, 0),
            vehicle_id=1,
        )
    with pytest.raises(NotFoundError):
        get_movement(db, 99)
    with pytest.raises(NotFoundError):
        record_exit(db, actor="sam", movement_id=99, exited_at=datetime(2026, 2, 1, 10, 0))
    movement = record_entry(
        db,
        actor="sam",
        yard_id=yard_id,
        kind="vehicle",
        subject_name="SF-9",
        entered_at=datetime(2026, 2, 1, 6, 0),
    )
    record_exit(
        db,
        actor="sam",
        movement_id=int(movement["id"]),
        exited_at=datetime(2026, 2, 2, 7, 0),
    )
    overstays = overstay_report(db, as_of=datetime(2026, 2, 3), threshold_hours=12)
    assert len(overstays) == 1 and overstays[0]["still_on_site"] is False
    assert gate_summary(db)["average_dwell_minutes"] == 25 * 60
    assert list_movements(db, yard_id=yard_id, kind="vehicle")
    with pytest.raises(ValidationError):
        list_movements(db, kind="drone")
