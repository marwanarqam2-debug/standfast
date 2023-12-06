"""Round-19 entities in the export envelope."""

from __future__ import annotations

from tests.test_intake import import_json, order, seed

from standfast.data_export import export_json
from standfast.store import Database


def test_export_includes_intake_entities(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    import_json(db, actor, [order("EDI-1", customer_id)])
    envelope = export_json(db, actor=actor)
    assert envelope["counts"]["intake_batches"] == 1
    batch = envelope["entities"]["intake_batches"][0]
    assert batch["reference"] == "INB-000001"
    assert batch["orders"][0]["idempotency_key"] == "EDI-1"
    assert batch["orders"][0]["lines"][0]["sku"] == "TUBE-48"


def test_export_includes_kpi_and_report_entities(db: Database, actor: str) -> None:
    from datetime import date

    from standfast.kpi import capture_snapshot
    from standfast.kpi_reports import set_threshold
    from standfast.report_builder import create_definition

    seed(db, actor)
    capture_snapshot(db, actor=actor, as_of=date(2026, 2, 1))
    set_threshold(db, actor=actor, kpi_key="units_out", max_value=10)
    create_definition(
        db, actor=actor, name="customers", spec={"entity": "customers", "columns": ["name"]}
    )
    envelope = export_json(db, actor=actor)
    snapshot = envelope["entities"]["kpi_snapshots"][0]
    assert snapshot["as_of"] == "2026-02-01"
    assert any(v["kpi_key"] == "units_out" for v in snapshot["values"])
    assert envelope["entities"]["kpi_thresholds"][0]["kpi_key"] == "units_out"
    definition = envelope["entities"]["report_definitions"][0]
    assert definition["name"] == "customers"
    assert definition["history"][0]["version"] == 1
    assert envelope["counts"]["kpi_snapshot_values"] >= 20
