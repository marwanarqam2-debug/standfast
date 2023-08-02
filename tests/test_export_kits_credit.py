"""Export covers kits, tagged units and credit snapshots."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.components import create_component
from standfast.credit import snapshot_credit
from standfast.data_export import export_json
from standfast.kits import create_kit, set_kit_item
from standfast.store import Database
from standfast.tagged_units import register_tagged_unit


def test_export_includes_new_entities(db: Database, actor: str) -> None:
    create_component(db, actor=actor, sku="HOIST-1", name="Hoist", category="access", stock_total=2)
    kit = create_kit(db, actor=actor, code="LIFT-KIT", name="Lift kit", discount_bp=500)
    set_kit_item(db, actor=actor, kit_id=kit["id"], sku="HOIST-1", quantity=1)
    register_tagged_unit(db, actor=actor, code="TAG-001", sku="HOIST-1")
    customer = create_customer(db, actor=actor, name="Acme")
    snapshot_credit(db, actor=actor, customer_id=customer["id"], as_of=date(2027, 1, 1))
    envelope = export_json(db, actor=actor)
    counts = envelope["counts"]
    assert counts["kits"] == 1
    assert counts["kit_items"] == 1
    assert counts["tagged_units"] == 1
    assert counts["scan_events"] == 1
    assert counts["credit_score_snapshots"] == 1
    assert envelope["entities"]["kits"][0]["items"][0]["quantity"] == 1
    assert envelope["entities"]["tagged_units"][0]["scan_events"][0]["event"] == "register"
