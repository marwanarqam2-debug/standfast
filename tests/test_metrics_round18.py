"""Metrics sections for round-18 subsystems."""

from __future__ import annotations

from datetime import date, datetime

from tests.test_gate import seed_yard
from tests.test_hp_lifecycle import active
from tests.test_waste import seed_streams

from standfast.analytics.metrics import collect_metrics
from standfast.gate import record_entry
from standfast.store import Database
from standfast.waste import record_consignment


def test_metrics_sections(db: Database) -> None:
    active(db)
    seed_streams(db)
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
    yard_id = seed_yard(db)
    record_entry(
        db,
        actor="sam",
        yard_id=yard_id,
        kind="visitor",
        subject_name="Jo",
        entered_at=datetime(2026, 2, 1, 9, 0),
    )
    metrics = collect_metrics(db, as_of=date(2026, 3, 20))
    assert metrics["hire_purchase"]["by_status"]["active"] == 1
    assert metrics["hire_purchase"]["units_committed"] == 60
    assert metrics["hire_purchase"]["arrears_cents"] > 0
    assert metrics["environment"]["diverted_weight_grams"] == 1000
    assert metrics["gate"]["on_site"] == 1
    assert metrics["gate"]["by_kind"]["visitor"] == 1
