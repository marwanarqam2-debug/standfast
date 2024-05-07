"""Erection progress/delay/hold-point reports."""

from __future__ import annotations

from datetime import date

from standfast.erection_lifecycle import complete_step, start_step
from standfast.erection_reports import delay_report, hold_points_report, progress_report
from standfast.store import Database
from test_erection_lifecycle import _active_plan


def test_reports(db: Database) -> None:
    _plan_id, (first, _second) = _active_plan(db)
    progress = progress_report(db, as_of=date(2026, 2, 5))
    assert len(progress) == 1
    assert progress[0]["progress_bp"] == 0
    assert progress[0]["overdue_steps"] == 1
    holds = hold_points_report(db, as_of=date(2026, 2, 5))
    assert len(holds) == 1
    assert holds[0]["days_remaining"] == 5
    delays = delay_report(db, as_of=date(2026, 2, 5))
    assert delays[0]["state"] == "overdue"
    assert delays[0]["delay_days"] == 2
    start_step(db, actor="sam", step_id=first, as_of=date(2026, 2, 2))
    complete_step(
        db,
        actor="sam",
        step_id=first,
        as_of=date(2026, 2, 5),
        delay_reason="Late delivery",
    )
    delays = delay_report(db, as_of=date(2026, 2, 5))
    assert delays[0]["state"] == "completed_late"
    assert delays[0]["delay_reason"] == "Late delivery"
    assert progress_report(db, as_of=date(2026, 2, 5))[0]["progress_bp"] == 4000
