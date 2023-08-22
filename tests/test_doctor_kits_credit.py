"""Doctor checks for kits, tagged units and credit snapshots."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.components import create_component
from standfast.credit import snapshot_credit
from standfast.doctor import doctor_report
from standfast.kits import create_kit, set_kit_item
from standfast.store import Database
from standfast.tagged_units import register_tagged_unit


def _check(report: dict, name: str) -> dict:  # type: ignore[type-arg]
    return next(check for check in report["checks"] if check["name"] == name)


def test_doctor_new_checks_clean_then_dirty(db: Database, actor: str) -> None:
    create_component(db, actor=actor, sku="HOIST-1", name="Hoist", category="access", stock_total=1)
    kit = create_kit(db, actor=actor, code="LIFT-KIT", name="Lift kit")
    set_kit_item(db, actor=actor, kit_id=kit["id"], sku="HOIST-1", quantity=1)
    register_tagged_unit(db, actor=actor, code="TAG-001", sku="HOIST-1")
    customer = create_customer(db, actor=actor, name="Acme")
    snapshot_credit(db, actor=actor, customer_id=customer["id"], as_of=date(2027, 1, 1))
    report = doctor_report(db)
    for name in (
        "active_kits_use_active_components",
        "active_kits_have_items",
        "tagged_units_within_pool",
        "credit_snapshots_sum_to_score",
    ):
        assert _check(report, name)["problems"] == 0, name
    create_kit(db, actor=actor, code="EMPTY-KIT", name="Empty")
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_total = 0 WHERE sku = 'HOIST-1'")
    report = doctor_report(db)
    assert _check(report, "active_kits_have_items")["problems"] == 1
    assert _check(report, "tagged_units_within_pool")["problems"] == 1
