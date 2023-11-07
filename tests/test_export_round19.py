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
