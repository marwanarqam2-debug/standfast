from __future__ import annotations

from datetime import date, timedelta

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hire_returns import return_items
from standfast.hires import (
    add_line,
    close_hire,
    create_hire,
    dispatch_hire,
    reserve_hire,
)
from standfast.inspections import (
    inspection_due,
    list_inspections,
    record_inspection,
    resolve_defect,
)
from standfast.jobs import complete_job, schedule_job, start_job
from standfast.store import Database

START = date(2026, 1, 5)


@pytest.fixture
def on_hire(db: Database, actor: str) -> dict:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube 3.0 m",
        category="tube",
        stock_total=500,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer["id"],
        start_date=START,
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=hire["id"], sku="TUBE-48-3M", quantity=10)
    reserve_hire(db, actor=actor, hire_id=hire["id"])
    dispatch_hire(db, actor=actor, hire_id=hire["id"])
    return hire


def test_statutory_cycle_is_seven_days(db: Database, actor: str, on_hire: dict) -> None:
    inspection = record_inspection(
        db, actor=actor, hire_id=on_hire["id"], inspected_on=START, result="pass"
    )
    assert inspection["next_due_date"] == "2026-01-12"
    assert inspection["inspector"] == actor
    assert inspection["defects"] == []
    # Month boundary: 28 Jan + 7 days = 4 Feb.
    later = record_inspection(
        db,
        actor=actor,
        hire_id=on_hire["id"],
        inspected_on=date(2026, 1, 28),
        result="advisory",
        defects=[("Guardrail toe-board loose", "minor")],
    )
    assert later["next_due_date"] == "2026-02-04"
    assert later["open_defect_count"] == 1


def test_override_brings_due_forward_with_reason_only(
    db: Database, actor: str, on_hire: dict
) -> None:
    brought_forward = record_inspection(
        db,
        actor=actor,
        hire_id=on_hire["id"],
        inspected_on=START,
        result="fail",
        defects=[("Missing ties on lift 3", "major")],
        next_due_date=date(2026, 1, 7),
        override_reason="re-inspect after ties fitted",
    )
    assert brought_forward["next_due_date"] == "2026-01-07"
    assert brought_forward["override_reason"] == "re-inspect after ties fitted"
    with pytest.raises(ValidationError) as raised:
        record_inspection(
            db,
            actor=actor,
            hire_id=on_hire["id"],
            inspected_on=START,
            result="pass",
            next_due_date=date(2026, 1, 7),
        )
    assert raised.value.code == "inspection_override_reason_required"
    with pytest.raises(ValidationError) as raised:
        record_inspection(
            db,
            actor=actor,
            hire_id=on_hire["id"],
            inspected_on=START,
            result="pass",
            next_due_date=date(2026, 1, 20),
            override_reason="customer asked nicely",
        )
    assert raised.value.code == "inspection_due_beyond_statutory"
    with pytest.raises(ValidationError) as raised:
        record_inspection(
            db,
            actor=actor,
            hire_id=on_hire["id"],
            inspected_on=START,
            result="pass",
            next_due_date=START,
            override_reason="same day",
        )
    assert raised.value.code == "inspection_due_not_after_inspection"


def test_result_and_defects_must_agree(db: Database, actor: str, on_hire: dict) -> None:
    with pytest.raises(ValidationError) as raised:
        record_inspection(db, actor=actor, hire_id=on_hire["id"], inspected_on=START, result="fail")
    assert raised.value.code == "inspection_fail_no_defects"
    with pytest.raises(ValidationError) as raised:
        record_inspection(
            db,
            actor=actor,
            hire_id=on_hire["id"],
            inspected_on=START,
            result="pass",
            defects=[("Base plate undermined", "critical")],
        )
    assert raised.value.code == "inspection_pass_with_serious_defect"
    with pytest.raises(ValidationError) as raised:
        record_inspection(
            db,
            actor=actor,
            hire_id=on_hire["id"],
            inspected_on=date.today() + timedelta(days=1),
            result="pass",
        )
    assert raised.value.code == "inspection_date_future"


def test_inspection_needs_on_hire_hire(db: Database, actor: str, on_hire: dict) -> None:
    return_items(db, actor=actor, hire_id=on_hire["id"], sku="TUBE-48-3M", returned=10)
    with pytest.raises(StateError) as raised:
        record_inspection(db, actor=actor, hire_id=on_hire["id"], inspected_on=START, result="pass")
    assert raised.value.code == "inspection_hire_not_on_hire"
    with pytest.raises(NotFoundError) as raised:
        record_inspection(db, actor=actor, hire_id=999, inspected_on=START, result="pass")
    assert raised.value.code == "hire_not_found"


def test_due_report_covers_overdue_upcoming_and_never_inspected(
    db: Database, actor: str, on_hire: dict
) -> None:
    # Never inspected: due from the hire start date.
    due = inspection_due(db, as_of=date(2026, 1, 9))
    assert len(due) == 1
    assert due[0]["never_inspected"] is True
    assert due[0]["next_due_date"] == "2026-01-05"
    assert due[0]["days_overdue"] == 4

    record_inspection(
        db, actor=actor, hire_id=on_hire["id"], inspected_on=date(2026, 1, 9), result="pass"
    )
    # Next due 16 Jan: not due on the 15th, due within a 2-day lookahead,
    # and 2 days overdue on the 18th.
    assert inspection_due(db, as_of=date(2026, 1, 15)) == []
    upcoming = inspection_due(db, as_of=date(2026, 1, 15), within_days=2)
    assert [(r["next_due_date"], r["days_overdue"]) for r in upcoming] == [("2026-01-16", -1)]
    overdue = inspection_due(db, as_of=date(2026, 1, 18))
    assert overdue[0]["days_overdue"] == 2
    assert overdue[0]["last_result"] == "pass"
    assert overdue[0]["never_inspected"] is False


def test_history_and_defect_resolution(db: Database, actor: str, on_hire: dict) -> None:
    first = record_inspection(
        db,
        actor=actor,
        hire_id=on_hire["id"],
        inspected_on=START,
        result="fail",
        defects=[("Missing ties", "critical"), ("Worn board", "minor")],
    )
    # Defects come back most severe first.
    assert [d["severity"] for d in first["defects"]] == ["critical", "minor"]
    critical = first["defects"][0]
    resolved = resolve_defect(
        db, actor=actor, defect_id=critical["id"], note="ties fitted and checked"
    )
    assert resolved["status"] == "resolved"
    assert resolved["resolved_by"] == actor
    with pytest.raises(StateError) as raised:
        resolve_defect(db, actor=actor, defect_id=critical["id"])
    assert raised.value.code == "defect_not_open"
    record_inspection(
        db, actor=actor, hire_id=on_hire["id"], inspected_on=date(2026, 1, 7), result="pass"
    )
    history = list_inspections(db, hire_id=on_hire["id"])
    assert [h["result"] for h in history] == ["fail", "pass"]
    assert history[0]["open_defect_count"] == 1  # the minor defect remains


def test_hire_cannot_close_with_open_critical_defect(
    db: Database, actor: str, on_hire: dict
) -> None:
    inspection = record_inspection(
        db,
        actor=actor,
        hire_id=on_hire["id"],
        inspected_on=START,
        result="fail",
        defects=[("Missing ties", "critical"), ("Worn board", "minor")],
    )
    return_items(db, actor=actor, hire_id=on_hire["id"], sku="TUBE-48-3M", returned=10)
    with pytest.raises(ConflictError) as raised:
        close_hire(db, actor=actor, hire_id=on_hire["id"])
    assert raised.value.code == "open_critical_defects"
    assert raised.value.exit_code == 1
    critical = inspection["defects"][0]
    resolve_defect(db, actor=actor, defect_id=critical["id"], note="ties fitted")
    # The open minor defect does not block closure.
    closed = close_hire(db, actor=actor, hire_id=on_hire["id"])
    assert closed["status"] == "closed"


def test_completing_inspect_job_records_inspection_atomically(
    db: Database, actor: str, on_hire: dict
) -> None:
    job = schedule_job(
        db,
        actor=actor,
        kind="inspect",
        scheduled_date=date(2026, 1, 12),
        start_time="09:00",
        end_time="10:00",
        hire_id=on_hire["id"],
    )
    start_job(db, actor=actor, job_id=job["id"])
    completed = complete_job(
        db,
        actor=actor,
        job_id=job["id"],
        inspection_result="advisory",
        inspection_defects=[("Ladder gate stiff", "minor")],
        inspected_on=date(2026, 1, 12),
    )
    assert completed["status"] == "completed"
    assert completed["inspection"]["result"] == "advisory"
    assert completed["inspection"]["job_id"] == job["id"]
    assert completed["inspection"]["next_due_date"] == "2026-01-19"
    assert len(list_inspections(db, hire_id=on_hire["id"])) == 1


def test_failed_inspection_rolls_back_job_completion(
    db: Database, actor: str, on_hire: dict
) -> None:
    job = schedule_job(
        db,
        actor=actor,
        kind="inspect",
        scheduled_date=date(2026, 1, 12),
        start_time="09:00",
        end_time="10:00",
        hire_id=on_hire["id"],
    )
    start_job(db, actor=actor, job_id=job["id"])
    with pytest.raises(ValidationError):
        complete_job(
            db,
            actor=actor,
            job_id=job["id"],
            inspection_result="fail",
            inspected_on=date(2026, 1, 12),
        )
    from standfast.diary import get_job

    assert get_job(db, job["id"])["status"] == "in_progress"
    assert list_inspections(db, hire_id=on_hire["id"]) == []


def test_inspection_result_refused_on_other_job_kinds(
    db: Database, actor: str, on_hire: dict
) -> None:
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 1, 12),
        start_time="09:00",
        end_time="10:00",
        hire_id=on_hire["id"],
    )
    start_job(db, actor=actor, job_id=job["id"])
    with pytest.raises(ValidationError) as raised:
        complete_job(
            db,
            actor=actor,
            job_id=job["id"],
            inspection_result="pass",
            inspected_on=date(2026, 1, 12),
        )
    assert raised.value.code == "job_inspection_kind_invalid"


def test_inspection_lookup_and_override_edges(db: Database, actor: str, on_hire: dict) -> None:
    with pytest.raises(NotFoundError) as raised:
        list_inspections(db, hire_id=999)
    assert raised.value.code == "hire_not_found"
    with pytest.raises(ValidationError) as raised:
        record_inspection(
            db,
            actor=actor,
            hire_id=on_hire["id"],
            inspected_on=START,
            result="pass",
            override_reason="no date given",
        )
    assert raised.value.code == "inspection_override_without_date"
    with pytest.raises(NotFoundError) as raised:
        resolve_defect(db, actor=actor, defect_id=999)
    assert raised.value.code == "defect_not_found"
    with pytest.raises(ValidationError) as raised:
        inspection_due(db, as_of=START, within_days=-1)
    assert raised.value.code == "int_negative"
