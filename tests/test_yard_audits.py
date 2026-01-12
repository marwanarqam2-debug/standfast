"""Yard safety audits: checklist, score, segregated actions, trend."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.yard_audit_reports import audit_summary, audit_trend
from standfast.yard_audits import (
    STANDARD_CHECKLIST,
    add_item,
    answer_item,
    cancel_audit,
    complete_action,
    complete_audit,
    get_audit,
    open_actions,
    schedule_audit,
    start_audit,
    verify_action,
)
from standfast.yards import create_yard


def _audit(db: Database) -> tuple[int, int]:
    yard = create_yard(db, actor="sam", name="North yard")
    audit = schedule_audit(
        db,
        actor="sam",
        yard_id=int(yard["id"]),
        auditor="pat",
        scheduled_on=date(2026, 3, 2),
    )
    assert audit["reference"] == f"YA-{int(audit['id']):06d}"
    assert audit["item_count"] == len(STANDARD_CHECKLIST)
    return int(yard["id"]), int(audit["id"])


def test_walk_score_and_segregated_action(db: Database) -> None:
    _yard_id, audit_id = _audit(db)
    with pytest.raises(StateError):
        complete_audit(db, actor="sam", audit_id=audit_id, completed_on=date(2026, 3, 2))
    start_audit(db, actor="sam", audit_id=audit_id, started_on=date(2026, 3, 2))
    items = get_audit(db, audit_id)["items"]
    # Fail needs a hazard; action needs owner and due date together.
    with pytest.raises(ValidationError):
        answer_item(db, actor="pat", item_id=int(items[0]["id"]), outcome="fail")
    with pytest.raises(ValidationError):
        answer_item(
            db,
            actor="pat",
            item_id=int(items[0]["id"]),
            outcome="fail",
            hazard="Bundles leaning over walkway",
            action_owner="jo",
        )
    failed = answer_item(
        db,
        actor="pat",
        item_id=int(items[0]["id"]),
        outcome="fail",
        hazard="Bundles leaning over walkway",
        action_owner="jo",
        action_due_on=date(2026, 3, 9),
    )
    for item in items[1:-1]:
        answer_item(db, actor="pat", item_id=int(item["id"]), outcome="pass")
    answer_item(db, actor="pat", item_id=int(items[-1]["id"]), outcome="na")
    completed = complete_audit(db, actor="pat", audit_id=audit_id, completed_on=date(2026, 3, 2))
    # 8 pass, 1 fail, 1 NA: NA excluded from both sides.
    assert completed["score_bp"] == 8889

    item_id = int(failed["id"])
    assert open_actions(db, as_of=date(2026, 3, 10))[0]["overdue"] is True
    complete_action(db, actor="jo", item_id=item_id, completed_on=date(2026, 3, 8))
    # Completer cannot verify; auditor cannot verify either.
    with pytest.raises(ConflictError):
        verify_action(db, actor="jo", item_id=item_id, verified_on=date(2026, 3, 9))
    with pytest.raises(ConflictError):
        verify_action(db, actor="pat", item_id=item_id, verified_on=date(2026, 3, 9))
    verified = verify_action(db, actor="sam", item_id=item_id, verified_on=date(2026, 3, 9))
    assert verified["action_status"] == "verified"
    # Frozen score does not move after verification.
    assert get_audit(db, audit_id)["score_bp"] == 8889


def test_pending_items_block_completion_and_cancel(db: Database) -> None:
    _yard_id, audit_id = _audit(db)
    start_audit(db, actor="sam", audit_id=audit_id, started_on=date(2026, 3, 2))
    with pytest.raises(StateError) as excinfo:
        complete_audit(db, actor="pat", audit_id=audit_id, completed_on=date(2026, 3, 2))
    assert "unanswered" in str(excinfo.value)
    cancelled = cancel_audit(db, actor="sam", audit_id=audit_id, reason="yard flooded")
    assert cancelled["status"] == "cancelled"


def test_custom_item_and_trend_summary(db: Database) -> None:
    yard_id, audit_id = _audit(db)
    extra = add_item(
        db,
        actor="pat",
        audit_id=audit_id,
        area="fuel_store",
        check_text="Bund integrity and spill kit present",
        severity="critical",
    )
    start_audit(db, actor="sam", audit_id=audit_id, started_on=date(2026, 3, 2))
    for item in get_audit(db, audit_id)["items"]:
        answer_item(db, actor="pat", item_id=int(item["id"]), outcome="pass")
    assert extra["area"] == "fuel_store"
    complete_audit(db, actor="pat", audit_id=audit_id, completed_on=date(2026, 3, 2))
    trend = audit_trend(db, yard_id=yard_id)
    assert trend["yards"][0]["average_score_bp"] == 10000
    assert trend["yards"][0]["by_month"] == [
        {"month": "2026-03", "audits": 1, "average_score_bp": 10000}
    ]
    summary = audit_summary(db, as_of=date(2026, 3, 3))
    assert summary["audits_by_status"]["completed"] == 1
    assert summary["pass_rate_bp"] == 10000
    assert summary["open_action_count"] == 0
