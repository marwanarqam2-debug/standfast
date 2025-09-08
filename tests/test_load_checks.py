"""Persisted load checks snapshot inputs and derived figures."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import NotFoundError
from standfast.load_checks import get_load_check, list_load_checks, record_load_check
from standfast.store import Database


def _record(db: Database, actor: str, **overrides: object) -> dict:
    values: dict[str, object] = {
        "title": "Bay 1 legs and ties",
        "checked_on": date(2027, 1, 4),
        "total_load_kg": "10000",
        "leg_count": 10,
        "ground_bearing_kpa": "100",
        "tie_duty_class": "medium",
        "tie_count": 2,
        "facade_area_m2": "100",
        "wind_speed_ms": "20",
        "solidity_bp": 5000,
    }
    values.update(overrides)
    return record_load_check(db, actor=actor, **values)  # type: ignore[arg-type]


def test_record_and_read_back(db: Database, actor: str) -> None:
    check = _record(db, actor)
    assert check["reference"] == "LDC-000001"
    assert check["overall_pass"] is True
    assert check["leg_load_kn"] == "9.80665"
    assert check["required_spreader_side_mm"] == 350
    assert "disclaimer" in check
    assert get_load_check(db, int(check["id"]))["title"] == "Bay 1 legs and ties"
    assert len(list_load_checks(db, overall_pass=True)) == 1
    assert list_load_checks(db, overall_pass=False) == []


def test_failing_check_recorded_honestly(db: Database, actor: str) -> None:
    check = _record(db, actor, proposed_spreader_side_mm=300, tie_count=1)
    assert check["bearing_pass"] is False
    assert check["tie_pass"] is False
    assert check["overall_pass"] is False


def test_missing_design_refused(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        _record(db, actor, design_id=99)


def test_load_check_document(db: Database, actor: str) -> None:
    from standfast.documents.core import render_document
    from standfast.documents.load_check import load_check_document

    check = _record(db, actor)
    document = load_check_document(db, int(check["id"]))
    assert document["kind"] == "load_check"
    text = render_document(document, format="text")
    assert "LDC-000001" in text
    assert "9.80665" in text
    assert "PASS" in text
    lowered = text.lower()
    assert "estimating" in lowered
    assert "assumptions" in lowered


def test_total_load_derived_from_saved_design(db: Database, actor: str) -> None:
    from decimal import Decimal

    from standfast.designs import save_design

    design = save_design(
        db,
        actor=actor,
        name="Bay facade",
        kind="facade",
        spec={"facade_length_m": "10", "height_m": "6"},
    )
    expected = Decimal(str(design["result"]["total_weight_kg"])) + Decimal(
        str(design["result"]["imposed_load_kg"])
    )
    check = _record(db, actor, total_load_kg=None, design_id=int(design["id"]))
    assert Decimal(str(check["total_load_kg"])) == expected
    assert check["design_reference"] == design["reference"]


def test_load_check_summary(db: Database, actor: str) -> None:
    from standfast.load_checks import load_check_summary

    empty = load_check_summary(db, as_of=date(2027, 1, 20))
    assert empty["checks"] == 0
    assert empty["pass_rate_bp"] is None
    _record(db, actor)
    _record(db, actor, tie_count=1)
    summary = load_check_summary(db, as_of=date(2027, 1, 20))
    assert summary["checks"] == 2
    assert summary["passing"] == 1
    assert summary["pass_rate_bp"] == 5000
