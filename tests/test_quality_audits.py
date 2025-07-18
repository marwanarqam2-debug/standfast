"""Internal quality audits: lifecycle, segregation, trend."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.quality_audit_findings import (
    add_action,
    add_finding,
    cancel_action,
    close_finding,
    complete_action,
    list_findings,
    overdue_actions,
    verify_action,
)
from standfast.quality_audit_reports import audit_summary, audit_trend
from standfast.quality_audits import (
    cancel_audit,
    close_audit,
    complete_audit,
    get_audit,
    list_audits,
    schedule_audit,
    start_audit,
)
from standfast.store import Database

D = date.fromisoformat


def _scheduled(db: Database) -> dict:
    return schedule_audit(
        db,
        actor="jo",
        title="Goods-in checks",
        scope_kind="process",
        process_name="goods-in",
        auditor="sam",
        scheduled_on=D("2026-12-28"),
        due_on=D("2026-12-30"),
    )


def _in_progress(db: Database) -> dict:
    audit = _scheduled(db)
    start_audit(db, actor="sam", audit_id=audit["id"], started_on=D("2026-12-28"))
    return audit


def test_schedule_scope_rules(db: Database) -> None:
    audit = _scheduled(db)
    assert audit["reference"] == "QA-000001"
    assert audit["status"] == "scheduled"
    with pytest.raises(ValidationError) as exc:
        schedule_audit(
            db,
            actor="jo",
            title="x",
            scope_kind="yard",
            auditor="sam",
            scheduled_on=D("2026-12-28"),
            due_on=D("2026-12-30"),
        )
    assert exc.value.code == "quality_audit_scope_required"
    with pytest.raises(ValidationError) as exc:
        schedule_audit(
            db,
            actor="jo",
            title="x",
            scope_kind="process",
            process_name="p",
            yard_id=1,
            auditor="sam",
            scheduled_on=D("2026-12-28"),
            due_on=D("2026-12-30"),
        )
    assert exc.value.code == "quality_audit_scope_conflict"
    with pytest.raises(ValidationError):
        schedule_audit(
            db,
            actor="jo",
            title="x",
            scope_kind="process",
            process_name="p",
            auditor="sam",
            scheduled_on=D("2026-12-30"),
            due_on=D("2026-12-28"),
        )


def test_full_lifecycle_with_segregation(db: Database) -> None:
    audit = _in_progress(db)
    finding = add_finding(
        db,
        actor="sam",
        audit_id=audit["id"],
        category="storage",
        severity="major",
        description="tubes stored on the walkway",
        requirement_ref="HS-4.2",
    )
    assert finding["reference"] == "QF-000001"
    action = add_action(
        db,
        actor="sam",
        finding_id=finding["id"],
        description="clear and mark the walkway",
        owner="jo",
        due_on=D("2027-01-05"),
    )
    assert list_findings(db, status="actioned")[0]["id"] == finding["id"]
    # finding cannot close over a live action
    with pytest.raises(StateError) as exc:
        close_finding(
            db,
            actor="sam",
            finding_id=finding["id"],
            closed_on=D("2027-01-03"),
            closure_evidence="photo",
        )
    assert exc.value.code == "audit_finding_actions_live"
    complete_action(
        db,
        actor="jo",
        action_id=action["id"],
        completed_on=D("2027-01-03"),
        completion_note="walkway clear",
    )
    # completer cannot verify their own work
    with pytest.raises(ConflictError) as exc:
        verify_action(
            db,
            actor="jo",
            action_id=action["id"],
            verified_on=D("2027-01-04"),
            verification_note="seen",
        )
    assert exc.value.code == "corrective_action_verification_segregated"
    verify_action(
        db,
        actor="sam",
        action_id=action["id"],
        verified_on=D("2027-01-04"),
        verification_note="walkway clear, markings renewed",
    )
    closed = close_finding(
        db,
        actor="sam",
        finding_id=finding["id"],
        closed_on=D("2027-01-04"),
        closure_evidence="verified action",
    )
    assert closed["status"] == "closed"
    complete_audit(db, actor="sam", audit_id=audit["id"], completed_on=D("2026-12-29"))
    # completer cannot close their own audit
    with pytest.raises(ConflictError) as exc:
        close_audit(db, actor="sam", audit_id=audit["id"], closed_on=D("2027-01-05"))
    assert exc.value.code == "quality_audit_closure_segregated"
    done = close_audit(
        db,
        actor="jo",
        audit_id=audit["id"],
        closed_on=D("2027-01-05"),
        closure_notes="all actions verified",
    )
    assert done["status"] == "closed"
    full = get_audit(db, audit["id"])
    assert full["findings"][0]["actions"][0]["status"] == "verified"
    assert list_audits(db, status="closed")[0]["reference"] == "QA-000001"


def test_critical_finding_cannot_be_accepted(db: Database) -> None:
    audit = _in_progress(db)
    finding = add_finding(
        db,
        actor="sam",
        audit_id=audit["id"],
        category="lifting",
        severity="critical",
        description="unrated slings in use",
    )
    with pytest.raises(ConflictError) as exc:
        close_finding(
            db,
            actor="sam",
            finding_id=finding["id"],
            closed_on=D("2026-12-29"),
            closure_evidence="risk accepted",
            accepted=True,
        )
    assert exc.value.code == "audit_finding_critical_accept"
    observation = add_finding(
        db,
        actor="sam",
        audit_id=audit["id"],
        category="paperwork",
        severity="observation",
        description="forms filed a day late",
    )
    accepted = close_finding(
        db,
        actor="sam",
        finding_id=observation["id"],
        closed_on=D("2026-12-29"),
        closure_evidence="within tolerance, monitor",
        accepted=True,
    )
    assert accepted["status"] == "accepted"


def test_close_blocked_by_open_findings_and_cancel(db: Database) -> None:
    audit = _in_progress(db)
    add_finding(
        db,
        actor="sam",
        audit_id=audit["id"],
        category="storage",
        severity="minor",
        description="labels faded",
    )
    complete_audit(db, actor="sam", audit_id=audit["id"], completed_on=D("2026-12-29"))
    with pytest.raises(StateError) as exc:
        close_audit(db, actor="jo", audit_id=audit["id"], closed_on=D("2026-12-30"))
    assert exc.value.code == "quality_audit_findings_open"
    cancelled = cancel_audit(db, actor="jo", audit_id=audit["id"], reason="superseded")
    assert cancelled["status"] == "cancelled"
    with pytest.raises(StateError):
        cancel_audit(db, actor="jo", audit_id=audit["id"], reason="again")


def test_overdue_actions_and_reports(db: Database) -> None:
    audit = _in_progress(db)
    finding = add_finding(
        db,
        actor="sam",
        audit_id=audit["id"],
        category="storage",
        severity="major",
        description="tubes on walkway",
    )
    action = add_action(
        db,
        actor="sam",
        finding_id=finding["id"],
        description="clear walkway",
        owner="jo",
        due_on=D("2027-01-05"),
    )
    overdue = overdue_actions(db, as_of=D("2027-01-09"))
    assert len(overdue) == 1 and overdue[0]["days_overdue"] == 4
    cancel_action(db, actor="sam", action_id=action["id"], reason="duplicate")
    assert overdue_actions(db, as_of=D("2027-01-09")) == []

    summary = audit_summary(db, as_of=D("2027-01-09"))
    assert summary["audits_by_status"]["in_progress"] == 1
    assert summary["findings_by_severity"]["major"] == 1
    assert summary["finding_closure_rate_bp"] == 0
    assert summary["overdue_audits"][0]["reference"] == "QA-000001"

    trend = audit_trend(db, date_from=D("2026-12-01"), date_to=D("2026-12-31"))
    assert trend["audit_count"] == 1 and trend["finding_count"] == 1
    assert trend["months"][0]["major"] == 1
    assert trend["categories"][0]["repeat"] is False
    empty = audit_trend(db, date_from=D("2025-01-01"), date_to=D("2025-01-31"))
    assert empty["finding_count"] == 0 and empty["months"] == []


def test_empty_summary_rates_are_null(db: Database) -> None:
    summary = audit_summary(db, as_of=D("2026-12-26"))
    assert summary["finding_closure_rate_bp"] is None
    assert summary["action_verification_rate_bp"] is None
