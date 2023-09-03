"""Waste streams/consignments: hazardous evidence, voiding, weights."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.waste import (
    create_stream,
    list_consignments,
    parse_weight_kg,
    record_consignment,
    void_consignment,
)


def seed_streams(db: Database) -> None:
    create_stream(
        db,
        actor="sam",
        code="timber-offcuts",
        name="Timber offcuts",
        category="timber",
        recyclable=True,
    )
    create_stream(
        db,
        actor="sam",
        code="contaminated-soil",
        name="Contaminated soil",
        category="hazardous",
        hazardous=True,
    )


def test_parse_weight_kg_exact() -> None:
    assert parse_weight_kg("1250.5") == 1_250_500
    assert parse_weight_kg("0.001") == 1
    for bad in ("1.0001", "0", "-3", "junk", ""):
        with pytest.raises(ValidationError):
            parse_weight_kg(bad)


def test_consignment_flow_and_void(db: Database) -> None:
    seed_streams(db)
    consignment = record_consignment(
        db,
        actor="sam",
        stream_code="TIMBER-OFFCUTS",
        carrier_name="GreenHaul",
        destination="City Recycling",
        destination_type="recycling",
        weight_grams=1_250_500,
        consigned_on=date(2026, 2, 1),
        cost_cents=4500,
        transfer_note_ref="TN-100",
    )
    assert consignment["reference"] == "WST-000001"
    assert len(list_consignments(db, status="recorded")) == 1
    voided = void_consignment(
        db,
        actor="sam",
        consignment_id=int(consignment["id"]),
        voided_on=date(2026, 2, 2),
        reason="duplicate ticket",
    )
    assert voided["status"] == "void"
    with pytest.raises(StateError):
        void_consignment(
            db,
            actor="sam",
            consignment_id=int(consignment["id"]),
            voided_on=date(2026, 2, 3),
            reason="again",
        )


def test_hazardous_needs_evidence(db: Database) -> None:
    seed_streams(db)
    with pytest.raises(ValidationError) as caught:
        record_consignment(
            db,
            actor="sam",
            stream_code="CONTAMINATED-SOIL",
            carrier_name="HazCo",
            destination="Treatment Plant",
            destination_type="treatment",
            weight_grams=500_000,
            consigned_on=date(2026, 2, 1),
        )
    assert caught.value.code == "waste_hazardous_evidence"
    ok = record_consignment(
        db,
        actor="sam",
        stream_code="CONTAMINATED-SOIL",
        carrier_name="HazCo",
        destination="Treatment Plant",
        destination_type="treatment",
        weight_grams=500_000,
        consigned_on=date(2026, 2, 1),
        carrier_licence="LIC-9",
        transfer_note_ref="TN-200",
    )
    assert ok["hazardous"] == 1


def test_stream_refusals(db: Database) -> None:
    seed_streams(db)
    with pytest.raises(ConflictError):
        create_stream(db, actor="sam", code="TIMBER-OFFCUTS", name="Again", category="timber")
    with pytest.raises(ValidationError):
        create_stream(db, actor="sam", code="MYSTERY", name="Mystery", category="hazardous")
