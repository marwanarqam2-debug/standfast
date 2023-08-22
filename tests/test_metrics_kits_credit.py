"""Metrics sections for kits, tagged units and credit."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_customer
from standfast.components import create_component
from standfast.credit import snapshot_credit
from standfast.kits import create_kit, set_kit_item
from standfast.store import Database
from standfast.tagged_units import register_tagged_unit


def test_metrics_new_sections(db: Database, actor: str) -> None:
    create_component(db, actor=actor, sku="HOIST-1", name="Hoist", category="access", stock_total=2)
    kit = create_kit(db, actor=actor, code="LIFT-KIT", name="Lift kit")
    set_kit_item(db, actor=actor, kit_id=kit["id"], sku="HOIST-1", quantity=1)
    create_kit(db, actor=actor, code="EMPTY-KIT", name="Empty")
    register_tagged_unit(db, actor=actor, code="TAG-001", sku="HOIST-1", serial="SN-1")
    customer = create_customer(db, actor=actor, name="Acme")
    snapshot_credit(db, actor=actor, customer_id=customer["id"], as_of=date(2027, 1, 1))
    result = collect_metrics(db, as_of=date(2027, 1, 1))
    assert result["kits"]["by_status"] == {"active": 2, "retired": 0}
    assert result["kits"]["active_empty_kits"] == 1
    assert result["tagged_units"]["by_status"]["in_yard"] == 1
    assert result["tagged_units"]["scan_events"] == 1
    assert result["tagged_units"]["serialised_units"] == 1
    assert result["credit"]["by_band"]["insufficient_history"] == 1
    assert result["credit"]["customers_scored"] == 1
