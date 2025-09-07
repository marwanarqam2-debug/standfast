"""Critical path exactness, cycle refusal, slippage arithmetic."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, ValidationError
from standfast.programme_phases import add_phase, start_phase
from standfast.programme_schedule import (
    add_dependency,
    critical_path,
    remove_dependency,
    slippage_report,
)
from standfast.programmes import create_programme
from standfast.store import Database

JAN4 = date(2027, 1, 4)


def _programme(db: Database, actor: str) -> int:
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    programme = create_programme(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Rollout",
        starts_on=JAN4,
        target_end_on=date(2027, 1, 31),
    )
    return int(programme["id"])


def _phase(db: Database, actor: str, programme_id: int, name: str, days: int) -> int:
    phase = add_phase(
        db,
        actor=actor,
        programme_id=programme_id,
        name=name,
        planned_start_on=JAN4,
        duration_days=days,
    )
    return int(phase["id"])


def test_critical_path_exact_with_lag_and_float(db: Database, actor: str) -> None:
    programme_id = _programme(db, actor)
    a = _phase(db, actor, programme_id, "A", 5)
    b = _phase(db, actor, programme_id, "B", 3)
    c = _phase(db, actor, programme_id, "C", 10)
    d = _phase(db, actor, programme_id, "D", 2)
    e = _phase(db, actor, programme_id, "E", 1)
    add_dependency(db, actor=actor, phase_id=b, depends_on_phase_id=a, lag_days=2)
    add_dependency(db, actor=actor, phase_id=d, depends_on_phase_id=b)
    add_dependency(db, actor=actor, phase_id=d, depends_on_phase_id=c)
    path = critical_path(db, programme_id)
    rows = {row["phase_id"]: row for row in path["phases"]}
    assert rows[a]["earliest_finish_on"] == "2027-01-08"
    assert rows[b]["earliest_start_on"] == "2027-01-11"  # finish + 1 + lag 2
    assert rows[b]["earliest_finish_on"] == "2027-01-13"
    assert rows[c]["earliest_finish_on"] == "2027-01-13"
    assert rows[d]["earliest_start_on"] == "2027-01-14"
    assert path["earliest_finish_on"] == "2027-01-15"
    assert path["slack_to_target_days"] == 16
    assert rows[e]["float_days"] == 11
    assert rows[e]["critical"] is False
    assert set(path["critical_phase_ids"]) == {a, b, c, d}


def test_cycle_duplicate_and_self_refused(db: Database, actor: str) -> None:
    programme_id = _programme(db, actor)
    a = _phase(db, actor, programme_id, "A", 2)
    b = _phase(db, actor, programme_id, "B", 2)
    add_dependency(db, actor=actor, phase_id=b, depends_on_phase_id=a)
    with pytest.raises(ConflictError) as cycle:
        add_dependency(db, actor=actor, phase_id=a, depends_on_phase_id=b)
    assert cycle.value.code == "programme_dependency_cycle"
    with pytest.raises(ConflictError) as duplicate:
        add_dependency(db, actor=actor, phase_id=b, depends_on_phase_id=a)
    assert duplicate.value.code == "programme_dependency_duplicate"
    with pytest.raises(ValidationError):
        add_dependency(db, actor=actor, phase_id=a, depends_on_phase_id=a)
    remove_dependency(db, actor=actor, phase_id=b, depends_on_phase_id=a)
    with pytest.raises(ValidationError):
        remove_dependency(db, actor=actor, phase_id=b, depends_on_phase_id=a)
    # after removal the reverse edge is legal again
    add_dependency(db, actor=actor, phase_id=a, depends_on_phase_id=b)


def test_slippage_forecast_exact(db: Database, actor: str) -> None:
    programme_id = _programme(db, actor)
    a = _phase(db, actor, programme_id, "A", 5)  # planned Jan4-8
    _phase(db, actor, programme_id, "B", 3)  # planned Jan4-6, never started
    start_phase(db, actor=actor, phase_id=a, actual_start_on=date(2027, 1, 6))
    report = slippage_report(db, as_of=date(2027, 1, 20))
    row = report["programmes"][0]
    # A forecast Jan8 + 2 delay = Jan10; B forecast Jan20 + 2 = Jan22
    assert row["forecast_finish_on"] == "2027-01-22"
    assert row["slippage_days"] == -9  # ahead of Jan31 target, signed
    late = {entry["name"]: entry for entry in row["late_phases"]}
    assert late["A"]["days_late"] == 12
    assert late["B"]["days_late"] == 14


def test_empty_programme_forecast_is_none(db: Database, actor: str) -> None:
    _programme(db, actor)
    report = slippage_report(db, as_of=date(2027, 1, 20))
    assert report["programmes"][0]["forecast_finish_on"] is None
    assert report["programmes"][0]["slippage_days"] is None
    path = critical_path(db, int(report["programmes"][0]["programme_id"]))
    assert path["earliest_finish_on"] is None
    assert path["critical_phase_ids"] == []


def test_programme_timeline_groups_by_site(db: Database, actor: str) -> None:
    from standfast.programme_schedule import programme_timeline

    programme_id = _programme(db, actor)
    _phase(db, actor, programme_id, "Erect", 5)
    timeline = programme_timeline(db, as_of=date(2027, 1, 20))
    assert timeline["sites"][0]["site_name"] == "No site"
    phase = timeline["sites"][0]["phases"][0]
    assert phase["phase_name"] == "Erect"
    assert phase["days_late"] == 12
