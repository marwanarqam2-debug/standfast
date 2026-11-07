"""Design-check sign-off document and welfare reminder generators."""

from __future__ import annotations

from datetime import date

from standfast.design_checks import (
    add_design_finding,
    decide_design_check,
    open_design_check,
)
from standfast.designs import save_design
from standfast.documents.core import render_document
from standfast.documents.design_check import design_check_document
from standfast.notification_templates import install_default_templates
from standfast.notification_welfare import (
    run_design_check_reminders,
    run_near_miss_reminders,
    run_welfare_reminders,
)
from standfast.notifications import list_notifications
from standfast.settings import set_setting
from standfast.store import Database
from standfast.welfare import run_welfare_check
from standfast.welfare_near_miss import log_near_miss
from standfast.workforce import add_crew_member, create_crew


def test_signoff_document_states_verdict_and_findings(db: Database, actor: str) -> None:
    design = save_design(
        db,
        actor=actor,
        name="Atrium",
        kind="birdcage",
        spec={"length_m": "6", "width_m": "4", "height_m": "6"},
    )
    check = open_design_check(db, actor=actor, design_id=int(design["id"]), checker="bea")
    open_doc = design_check_document(db, int(check["id"]))
    assert open_doc["kind"] == "design_check_signoff"
    assert "not a sign-off" in render_document(open_doc, format="text")
    add_design_finding(
        db,
        actor="bea",
        check_id=int(check["id"]),
        severity="minor",
        category="documentation",
        description="drawing revision not cited",
    )
    decide_design_check(db, actor="bea", check_id=int(check["id"]), summary="sound")
    document = design_check_document(db, int(check["id"]))
    text = render_document(document, format="text")
    assert "pass_with_comments" in text
    assert "drawing revision not cited" in text
    assert "bea (independent of the designer)" in text


def test_reminders_queue_once_per_week(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    crew = create_crew(db, actor=actor, name="Alpha")
    member = add_crew_member(
        db, actor=actor, crew_id=int(crew["id"]), name="Pat", hourly_rate_cents=2500
    )
    # No worked time: band is ok, so no welfare reminder queues.
    run_welfare_check(db, actor=actor, member_id=int(member["id"]), as_of=date(2026, 12, 27))
    assert run_welfare_reminders(db, actor=actor, as_of=date(2026, 12, 27))["queued"] == 0
    log_near_miss(
        db,
        actor=actor,
        occurred_on=date(2026, 12, 20),
        category="falling_object",
        severity="critical",
        description="standard dropped",
    )
    first = run_near_miss_reminders(db, actor=actor, as_of=date(2026, 12, 27))
    second = run_near_miss_reminders(db, actor=actor, as_of=date(2026, 12, 27))
    assert first["queued"] == 1
    assert second["queued"] == 0
    design = save_design(
        db,
        actor=actor,
        name="Atrium",
        kind="birdcage",
        spec={"length_m": "6", "width_m": "4", "height_m": "6"},
    )
    open_design_check(
        db,
        actor=actor,
        design_id=int(design["id"]),
        checker="bea",
        requested_on=date(2026, 12, 1),
    )
    stale = run_design_check_reminders(db, actor=actor, as_of=date(2026, 12, 27))
    assert stale["queued"] == 1
    codes = {str(row["template_code"]) for row in list_notifications(db)}
    assert {"near_miss_serious_open", "design_check_stale"} <= codes
