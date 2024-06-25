"""Doctor testing/fleet/request checks."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component
from standfast.doctor import doctor_report
from standfast.store import Database
from standfast.testing import create_regime, record_test

DAY = date(2026, 12, 25)


def _problems(db: Database) -> set[str]:
    report = doctor_report(db)
    return {c["name"] for c in report["checks"] if c["status"] == "problem"}


def test_doctor_testing_checks_clean_then_dirty(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=100,
    )
    regime = create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    record_test(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        quantity_tested=10,
        quantity_failed=2,
        tester="pat",
        tested_on=DAY,
        regime_id=regime["id"],
    )
    report = doctor_report(db)
    assert len(report["checks"]) == 51
    assert _problems(db) == set()
    with db.transaction() as conn:
        conn.execute("UPDATE component_tests SET kind = 'load'")
    assert "component_test_regime_consistency" in _problems(db)
