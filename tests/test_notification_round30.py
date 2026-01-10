"""Round-30 reminders: overdue investigations, undecided recommendations."""

from __future__ import annotations

from datetime import date

from standfast.incidents import record_incident
from standfast.investigation_actions import add_recommendation
from standfast.investigations import open_investigation
from standfast.notification_operations import (
    run_investigation_reminders,
)
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import set_setting
from standfast.store import Database

D = date.fromisoformat


def _prepare(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")


def test_templates_installed(db: Database, actor: str) -> None:
    _prepare(db, actor)
    codes = {t["code"] for t in list_templates(db)}
    assert len(codes) == 43
    assert {"investigation_overdue", "recommendation_undecided"} <= codes


def test_investigation_reminders_idempotent(db: Database, actor: str) -> None:
    _prepare(db, actor)
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=D("2026-12-20"),
        severity="moderate",
        description="Board slipped",
        reported_by="Jo Mercer",
        reported_on=D("2026-12-20"),
    )
    investigation = open_investigation(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        title="Board slip investigation",
        lead_investigator="lee",
        opened_on=D("2026-12-21"),
        due_on=D("2027-01-04"),
    )
    add_recommendation(
        db,
        actor="lee",
        investigation_id=int(investigation["id"]),
        description="Fit toe boards",
        owner="pat",
        due_on=D("2027-01-06"),
    )
    first = run_investigation_reminders(db, actor=actor, as_of=D("2027-01-10"))
    assert first["queued"] == 2
    again = run_investigation_reminders(db, actor=actor, as_of=D("2027-01-10"))
    assert again["queued"] == 0
    # next week both resurface
    later = run_investigation_reminders(db, actor=actor, as_of=D("2027-01-18"))
    assert later["queued"] == 2
