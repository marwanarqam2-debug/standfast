"""Component lifecycle events: coherence, chronology, expected life."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.lifecycle import (
    component_lifecycle,
    list_lifecycle_events,
    record_lifecycle_event,
    set_expected_life,
)
from standfast.store import Database


@pytest.fixture
def tubes(db: Database, actor: str) -> str:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube 48mm",
        category="tube",
        stock_total=100,
        replacement_cost_cents=1_200,
    )
    return "TUBE-48"


def test_record_and_show_fleet(db: Database, actor: str, tubes: str) -> None:
    event = record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="acquired",
        quantity=100,
        occurred_on=date(2020, 1, 15),
        unit_cost_cents=900,
        supplier_name="SteelCo",
    )
    assert event["sku"] == tubes
    assert event["unit_cost_cents"] == 900
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="commissioned",
        quantity=90,
        occurred_on=date(2020, 2, 1),
    )
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="refurbished",
        quantity=20,
        occurred_on=date(2023, 6, 1),
    )
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="retired",
        quantity=10,
        occurred_on=date(2024, 1, 1),
    )
    record = component_lifecycle(db, tubes)
    assert record["acquired_quantity"] == 100
    assert record["commissioned_quantity"] == 90
    assert record["refurbished_quantity"] == 20
    assert record["retired_quantity"] == 10
    assert record["effective_fleet_quantity"] == 100
    assert record["in_service_quantity"] == 90
    assert record["in_service_since"] == "2020-01-15"
    assert record["event_count"] == 4
    assert [item["kind"] for item in record["events"]] == [
        "acquired",
        "commissioned",
        "refurbished",
        "retired",
    ]
    # events are history: stock pools do not move
    assert record["stock_total"] == 100


def test_commissioned_opening_balance_without_acquisition(
    db: Database, actor: str, tubes: str
) -> None:
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="commissioned",
        quantity=100,
        occurred_on=date(2019, 1, 1),
    )
    record = component_lifecycle(db, tubes)
    assert record["effective_fleet_quantity"] == 100
    assert record["in_service_quantity"] == 100


def test_coherence_refusals(db: Database, actor: str, tubes: str) -> None:
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="acquired",
        quantity=50,
        occurred_on=date(2020, 1, 1),
    )
    with pytest.raises(ConflictError) as caught:
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="commissioned",
            quantity=51,
            occurred_on=date(2020, 2, 1),
        )
    assert caught.value.code == "lifecycle_commission_exceeds_acquired"
    with pytest.raises(ConflictError) as caught:
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="retired",
            quantity=51,
            occurred_on=date(2020, 2, 1),
        )
    assert caught.value.code == "lifecycle_retire_exceeds_fleet"
    with pytest.raises(ConflictError) as caught:
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="refurbished",
            quantity=51,
            occurred_on=date(2020, 2, 1),
        )
    assert caught.value.code == "lifecycle_refurbish_exceeds_fleet"
    # retiring everything leaves nothing to refurbish
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="retired",
        quantity=50,
        occurred_on=date(2021, 1, 1),
    )
    with pytest.raises(ConflictError):
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="refurbished",
            quantity=1,
            occurred_on=date(2021, 2, 1),
        )


def test_history_is_chronological(db: Database, actor: str, tubes: str) -> None:
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="acquired",
        quantity=10,
        occurred_on=date(2022, 5, 1),
    )
    with pytest.raises(ConflictError) as caught:
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="acquired",
            quantity=10,
            occurred_on=date(2022, 4, 30),
        )
    assert caught.value.code == "lifecycle_event_out_of_order"
    # same-day events are fine
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="commissioned",
        quantity=10,
        occurred_on=date(2022, 5, 1),
    )


def test_validation(db: Database, actor: str, tubes: str) -> None:
    with pytest.raises(NotFoundError):
        record_lifecycle_event(
            db,
            actor=actor,
            sku="NOPE",
            kind="acquired",
            quantity=1,
            occurred_on=date(2020, 1, 1),
        )
    with pytest.raises(ValidationError):
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="lost",
            quantity=1,
            occurred_on=date(2020, 1, 1),
        )
    with pytest.raises(ValidationError):
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="acquired",
            quantity=0,
            occurred_on=date(2020, 1, 1),
        )
    with pytest.raises(ValidationError):
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="acquired",
            quantity=1,
            occurred_on=date(2020, 1, 1),
            unit_cost_cents=-5,
        )
    with pytest.raises(ValidationError) as caught:
        record_lifecycle_event(
            db,
            actor=actor,
            sku=tubes,
            kind="retired",
            quantity=1,
            occurred_on=date(2020, 1, 1),
            supplier_name="SteelCo",
        )
    assert caught.value.code == "lifecycle_supplier_not_acquired"
    with pytest.raises(ValidationError):
        record_lifecycle_event(
            db,
            actor=" ",
            sku=tubes,
            kind="acquired",
            quantity=1,
            occurred_on=date(2020, 1, 1),
        )


def test_expected_life(db: Database, actor: str, tubes: str) -> None:
    assert component_lifecycle(db, tubes)["expected_life_years"] == 0
    record = set_expected_life(db, actor=actor, sku=tubes, years=15)
    assert record["expected_life_years"] == 15
    record = set_expected_life(db, actor=actor, sku=tubes, years=0)
    assert record["expected_life_years"] == 0
    with pytest.raises(ValidationError):
        set_expected_life(db, actor=actor, sku=tubes, years=101)
    with pytest.raises(ValidationError):
        set_expected_life(db, actor=actor, sku=tubes, years=-1)


def test_list_events_filters(db: Database, actor: str, tubes: str) -> None:
    create_component(db, actor=actor, sku="BOARD-13", name="Board", category="board")
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="acquired",
        quantity=10,
        occurred_on=date(2020, 1, 1),
    )
    record_lifecycle_event(
        db,
        actor=actor,
        sku="BOARD-13",
        kind="acquired",
        quantity=20,
        occurred_on=date(2020, 2, 1),
    )
    record_lifecycle_event(
        db,
        actor=actor,
        sku=tubes,
        kind="retired",
        quantity=2,
        occurred_on=date(2021, 1, 1),
    )
    assert len(list_lifecycle_events(db)) == 3
    assert len(list_lifecycle_events(db, sku=tubes)) == 2
    assert len(list_lifecycle_events(db, kind="acquired")) == 2
    assert len(list_lifecycle_events(db, limit=1)) == 1
    with pytest.raises(ValidationError):
        list_lifecycle_events(db, kind="lost")
    with pytest.raises(ValidationError):
        list_lifecycle_events(db, limit=0)
    with pytest.raises(NotFoundError):
        list_lifecycle_events(db, sku="NOPE")
