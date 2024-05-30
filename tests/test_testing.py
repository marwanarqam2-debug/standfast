"""Component testing: regimes and atomic batch pool moves."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.components import create_component, get_component
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.testing import (
    create_regime,
    get_test,
    list_regimes,
    list_tests,
    record_test,
    retire_regime,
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


def test_regime_for_category_and_component(db: Database) -> None:
    _seed(db)
    regime = create_regime(
        db,
        actor="sam",
        code="coupler-visual",
        name="Coupler visual",
        kind="visual",
        method="visual inspection for cracks",
        interval_days=180,
        category="coupler",
    )
    assert regime["code"] == "COUPLER-VISUAL"
    assert regime["component_sku"] is None
    specific = create_regime(
        db,
        actor="sam",
        code="tube-load",
        name="Tube load",
        kind="load",
        method="proof load to 1.5x working load",
        interval_days=365,
        sku="TUBE-1",
    )
    assert specific["component_sku"] == "TUBE-1"
    assert [row["code"] for row in list_regimes(db)] == ["COUPLER-VISUAL", "TUBE-LOAD"]
    assert [row["code"] for row in list_regimes(db, category="coupler")] == ["COUPLER-VISUAL"]


def test_regime_target_validation(db: Database) -> None:
    _seed(db)
    with pytest.raises(ValidationError):
        create_regime(
            db,
            actor="sam",
            code="X",
            name="x",
            kind="visual",
            method="look",
            interval_days=30,
        )
    with pytest.raises(ValidationError):
        create_regime(
            db,
            actor="sam",
            code="X",
            name="x",
            kind="visual",
            method="look",
            interval_days=30,
            sku="TUBE-1",
            category="tube",
        )
    with pytest.raises(ValidationError):
        create_regime(
            db,
            actor="sam",
            code="X",
            name="x",
            kind="visual",
            method="look",
            interval_days=0,
            category="tube",
        )
    with pytest.raises(ValidationError):
        create_regime(
            db,
            actor="sam",
            code="X",
            name="x",
            kind="visual",
            method="look",
            interval_days=30,
            category="tube",
            sample_bp=10001,
        )


def test_regime_duplicate_code_and_coverage(db: Database) -> None:
    _seed(db)
    create_regime(
        db,
        actor="sam",
        code="CV",
        name="cv",
        kind="visual",
        method="look",
        interval_days=180,
        category="coupler",
    )
    with pytest.raises(ConflictError):
        create_regime(
            db,
            actor="sam",
            code="cv",
            name="again",
            kind="load",
            method="load",
            interval_days=365,
            category="tube",
        )
    with pytest.raises(ConflictError):
        create_regime(
            db,
            actor="sam",
            code="CV2",
            name="again",
            kind="visual",
            method="look",
            interval_days=90,
            category="coupler",
        )
    # A component-specific regime may shadow the category one.
    create_regime(
        db,
        actor="sam",
        code="CV-SPEC",
        name="spec",
        kind="visual",
        method="look",
        interval_days=90,
        sku="COUPLER-1",
    )


def test_retire_regime_frees_coverage(db: Database) -> None:
    _seed(db)
    regime = create_regime(
        db,
        actor="sam",
        code="CV",
        name="cv",
        kind="visual",
        method="look",
        interval_days=180,
        category="coupler",
    )
    retired = retire_regime(db, actor="sam", regime_id=int(regime["id"]))
    assert retired["status"] == "retired"
    with pytest.raises(StateError):
        retire_regime(db, actor="sam", regime_id=int(regime["id"]))
    create_regime(
        db,
        actor="sam",
        code="CV2",
        name="cv2",
        kind="visual",
        method="look",
        interval_days=90,
        category="coupler",
    )


def test_record_test_moves_failures_to_quarantine(db: Database) -> None:
    _seed(db)
    regime = create_regime(
        db,
        actor="sam",
        code="CV",
        name="cv",
        kind="visual",
        method="look",
        interval_days=180,
        category="coupler",
    )
    record = record_test(
        db,
        actor="sam",
        sku="COUPLER-1",
        quantity_tested=40,
        quantity_failed=3,
        tester="pat",
        tested_on=DAY,
        regime_id=int(regime["id"]),
    )
    assert record["reference"] == "TEST-000001"
    assert record["quantity_passed"] == 37
    assert record["stock_quarantined"] == 3
    component = get_component(db, "COUPLER-1")
    assert component["stock_quarantined"] == 3
    assert component["available"] == 97
    assert get_test(db, int(record["id"]))["regime_code"] == "CV"
    assert len(list_tests(db, sku="COUPLER-1")) == 1


def test_retest_releases_passed_units(db: Database) -> None:
    _seed(db)
    record_test(
        db,
        actor="sam",
        sku="TUBE-1",
        quantity_tested=10,
        quantity_failed=4,
        tester="pat",
        tested_on=DAY,
        kind="visual",
        method="look",
    )
    assert get_component(db, "TUBE-1")["available"] == 46
    record = record_test(
        db,
        actor="sam",
        sku="TUBE-1",
        quantity_tested=4,
        quantity_failed=1,
        tester="pat",
        tested_on=DAY,
        kind="visual",
        method="look",
        source_pool="quarantine",
    )
    assert record["stock_quarantined"] == 1
    assert get_component(db, "TUBE-1")["available"] == 49


def test_record_test_caps(db: Database) -> None:
    _seed(db)
    with pytest.raises(ConflictError):
        record_test(
            db,
            actor="sam",
            sku="TUBE-1",
            quantity_tested=51,
            quantity_failed=0,
            tester="pat",
            kind="visual",
            method="look",
        )
    with pytest.raises(ConflictError):
        record_test(
            db,
            actor="sam",
            sku="TUBE-1",
            quantity_tested=1,
            quantity_failed=0,
            tester="pat",
            kind="visual",
            method="look",
            source_pool="quarantine",
        )
    with pytest.raises(ValidationError):
        record_test(
            db,
            actor="sam",
            sku="TUBE-1",
            quantity_tested=10,
            quantity_failed=11,
            tester="pat",
            kind="visual",
            method="look",
        )
    with pytest.raises(ValidationError):
        record_test(
            db,
            actor="sam",
            sku="TUBE-1",
            quantity_tested=10,
            quantity_failed=0,
            tester="pat",
        )


def test_record_test_regime_mismatch(db: Database) -> None:
    _seed(db)
    regime = create_regime(
        db,
        actor="sam",
        code="CV",
        name="cv",
        kind="visual",
        method="look",
        interval_days=180,
        category="coupler",
    )
    with pytest.raises(ValidationError):
        record_test(
            db,
            actor="sam",
            sku="TUBE-1",
            quantity_tested=1,
            quantity_failed=0,
            tester="pat",
            regime_id=int(regime["id"]),
        )
    with pytest.raises(ValidationError):
        record_test(
            db,
            actor="sam",
            sku="COUPLER-1",
            quantity_tested=1,
            quantity_failed=0,
            tester="pat",
            regime_id=int(regime["id"]),
            kind="load",
        )
    retire_regime(db, actor="sam", regime_id=int(regime["id"]))
    with pytest.raises(StateError):
        record_test(
            db,
            actor="sam",
            sku="COUPLER-1",
            quantity_tested=1,
            quantity_failed=0,
            tester="pat",
            regime_id=int(regime["id"]),
        )
