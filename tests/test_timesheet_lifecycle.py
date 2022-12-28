from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.timesheet_lifecycle import (
    approve_timesheet,
    mark_timesheet_paid,
    reject_timesheet,
    submit_timesheet,
)
from standfast.timesheets import add_entry, create_timesheet
from standfast.workforce import add_crew_member, create_crew

MONDAY = date(2026, 12, 21)


def _sheet(db: Database) -> int:
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2400
    )
    member_id = int(crew["members"][0]["id"])
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=480)
    return sid


def test_submit_approve_pay_flow(db: Database) -> None:
    sid = _sheet(db)
    with pytest.raises(StateError):
        approve_timesheet(db, actor="pat", timesheet_id=sid)
    sheet = submit_timesheet(db, actor="sam", timesheet_id=sid)
    assert sheet["status"] == "submitted"
    # Entries are frozen once submitted.
    with pytest.raises(StateError) as caught:
        add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=10)
    assert caught.value.code == "timesheet_not_editable"
    # Segregation: submitter cannot approve or reject.
    with pytest.raises(ConflictError) as caught:
        approve_timesheet(db, actor="sam", timesheet_id=sid)
    assert caught.value.code == "timesheet_segregation"
    with pytest.raises(ConflictError):
        reject_timesheet(db, actor="sam", timesheet_id=sid, reason="no")
    sheet = approve_timesheet(db, actor="pat", timesheet_id=sid)
    assert sheet["status"] == "approved"
    sheet = mark_timesheet_paid(db, actor="pat", timesheet_id=sid)
    assert sheet["status"] == "paid"
    with pytest.raises(StateError):
        mark_timesheet_paid(db, actor="pat", timesheet_id=sid)


def test_reject_edit_resubmit(db: Database) -> None:
    sid = _sheet(db)
    submit_timesheet(db, actor="sam", timesheet_id=sid)
    with pytest.raises(ValidationError):
        reject_timesheet(db, actor="pat", timesheet_id=sid, reason="  ")
    sheet = reject_timesheet(db, actor="pat", timesheet_id=sid, reason="missing travel")
    assert sheet["status"] == "rejected"
    # Editing a rejected sheet returns it to draft and clears rejection.
    sheet = add_entry(
        db,
        actor="sam",
        timesheet_id=sid,
        entry_date=date(2026, 12, 22),
        minutes=30,
        kind="travel",
    )
    assert sheet["status"] == "draft"
    assert sheet["rejection_reason"] is None
    sheet = submit_timesheet(db, actor="sam", timesheet_id=sid)
    assert sheet["status"] == "submitted"


def test_empty_sheet_cannot_submit(db: Database) -> None:
    crew = create_crew(db, actor="sam", name="Beta")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2400
    )
    sheet = create_timesheet(
        db, actor="sam", member_id=int(crew["members"][0]["id"]), week_start=MONDAY
    )
    with pytest.raises(ConflictError) as caught:
        submit_timesheet(db, actor="sam", timesheet_id=int(sheet["id"]))
    assert caught.value.code == "timesheet_empty"


def test_create_crew_week_skips_existing(db: Database) -> None:
    from standfast.timesheet_lifecycle import create_crew_week

    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2400
    )
    member_id = int(crew["members"][0]["id"])
    _crew_id = int(crew["id"])
    create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    result = create_crew_week(db, actor="sam", crew_id=_crew_id, week_start=MONDAY)
    assert result["created"] == []
    assert result["skipped"][0]["reason"] == "already_exists"
    result = create_crew_week(db, actor="sam", crew_id=_crew_id, week_start=date(2026, 12, 28))
    assert len(result["created"]) == 1
    assert result["created"][0]["status"] == "draft"
