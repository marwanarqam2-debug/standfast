"""Testing due/overdue/quarantine/summary reports."""

from __future__ import annotations

from datetime import date, timedelta

from standfast.components import create_component
from standfast.store import Database
from standfast.testing import create_regime, record_test
from standfast.testing_reports import (
    quarantine_report,
    testing_due_report,
    testing_overdue_report,
    testing_summary_report,
)

DAY = date(2026, 12, 25)


def _seed(db: Database) -> None:
    create_component(
        db,
        actor="sam",
        sku="COUPLER-1",
        name="Double coupler",
        category="coupler",
        stock_total=100,
    )
    create_component(db, actor="sam", sku="TUBE-1", name="Tube 6m", category="tube", stock_total=50)
    create_regime(
        db,
        actor="sam",
        code="CV",
        name="cv",
        kind="visual",
        method="look",
        interval_days=180,
        category="coupler",
        sample_bp=5000,
    )
    create_regime(
        db,
        actor="sam",
        code="TV",
        name="tv",
        kind="visual",
        method="look",
        interval_days=90,
        category="tube",
    )


def test_never_tested_is_due_immediately(db: Database) -> None:
    _seed(db)
    rows = testing_due_report(db, as_of=DAY)
    assert len(rows) == 2
    assert all(row["state"] == "never_tested" for row in rows)
    assert all(row["next_due_on"] is None for row in rows)
    coupler = next(row for row in rows if row["sku"] == "COUPLER-1")
    assert coupler["yard_pool"] == 100
    assert coupler["required_sample_units"] == 50
    assert len(testing_overdue_report(db, as_of=DAY)) == 2


def test_due_states_and_dates(db: Database) -> None:
    _seed(db)
    record_test(
        db,
        actor="sam",
        sku="COUPLER-1",
        quantity_tested=50,
        quantity_failed=2,
        tester="pat",
        tested_on=DAY - timedelta(days=200),
        kind="visual",
        method="look",
    )
    record_test(
        db,
        actor="sam",
        sku="TUBE-1",
        quantity_tested=50,
        quantity_failed=0,
        tester="pat",
        tested_on=DAY - timedelta(days=80),
        kind="visual",
        method="look",
    )
    rows = {row["sku"]: row for row in testing_due_report(db, as_of=DAY)}
    assert rows["COUPLER-1"]["state"] == "overdue"
    assert rows["COUPLER-1"]["days_overdue"] == 20
    assert rows["COUPLER-1"]["next_due_on"] == (DAY - timedelta(days=20)).isoformat()
    assert rows["TUBE-1"]["state"] == "due_soon"
    assert [row["sku"] for row in testing_overdue_report(db, as_of=DAY)] == ["COUPLER-1"]


def test_specific_regime_shadows_category(db: Database) -> None:
    _seed(db)
    create_regime(
        db,
        actor="sam",
        code="CV-SPEC",
        name="spec",
        kind="visual",
        method="look",
        interval_days=30,
        sku="COUPLER-1",
    )
    rows = testing_due_report(db, as_of=DAY, sku="COUPLER-1")
    assert len(rows) == 1
    assert rows[0]["regime_code"] == "CV-SPEC"
    assert rows[0]["interval_days"] == 30


def test_quarantine_and_summary_reports(db: Database) -> None:
    _seed(db)
    record_test(
        db,
        actor="sam",
        sku="COUPLER-1",
        quantity_tested=40,
        quantity_failed=4,
        tester="pat",
        tested_on=DAY,
        kind="visual",
        method="look",
    )
    record_test(
        db,
        actor="sam",
        sku="TUBE-1",
        quantity_tested=10,
        quantity_failed=0,
        tester="pat",
        tested_on=DAY,
        kind="load",
        method="proof",
    )
    quarantine = quarantine_report(db)
    assert len(quarantine) == 1
    assert quarantine[0]["sku"] == "COUPLER-1"
    assert quarantine[0]["stock_quarantined"] == 4
    assert quarantine[0]["quarantined_bp_of_owned"] == 400
    assert quarantine[0]["lifetime_failures"] == 4
    summary = {(row["category"], row["kind"]): row for row in testing_summary_report(db)}
    assert summary[("coupler", "visual")]["pass_rate_bp"] == 9000
    assert summary[("tube", "load")]["pass_rate_bp"] == 10000
    assert len(testing_summary_report(db, category="tube")) == 1
