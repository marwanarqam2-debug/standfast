"""Round-18 entities in the export envelope."""

from __future__ import annotations

from datetime import date, datetime

from tests.test_gate import seed_yard
from tests.test_hp_lifecycle import active
from tests.test_waste import seed_streams

from standfast.data_export import export_json
from standfast.gate import record_entry
from standfast.store import Database
from standfast.waste import record_consignment


def test_export_includes_round18_entities(db: Database) -> None:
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
    envelope = export_json(db, actor="sam")
    counts = envelope["counts"]
    assert counts["hp_agreements"] == 1
    assert counts["hp_schedule"] == 12
    assert counts["waste_consignments"] == 1
    assert counts["gate_movements"] == 1
    agreement = envelope["entities"]["hp_agreements"][0]
    assert agreement["lines"], "hp lines nest under the agreement"
