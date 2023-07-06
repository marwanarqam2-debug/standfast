"""Opt-in induction gate on job scheduling."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_site_ops import seed

from standfast.errors import ConflictError
from standfast.jobs import reschedule_job, schedule_job
from standfast.settings import set_setting
from standfast.site_ops import record_induction
from standfast.store import Database


def _enable(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="sites.require_inductions", value=1)


def test_gate_off_by_default_grandfathers(db: Database, actor: str) -> None:
    ids = seed(db, actor)  # seed already scheduled without inductions
    job = schedule_job(
        db,
        actor=actor,
        kind="inspect",
        scheduled_date=date(2026, 3, 3),
        start_time="08:00",
        end_time="10:00",
        hire_id=ids["hire_id"],
        site_id=ids["site_id"],
        crew_id=ids["crew_id"],
    )
    assert job["status"] == "scheduled"


def test_gate_refuses_uninducted_then_allows(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    _enable(db, actor)
    with pytest.raises(ConflictError) as caught:
        schedule_job(
            db,
            actor=actor,
            kind="inspect",
            scheduled_date=date(2026, 3, 3),
            start_time="08:00",
            end_time="10:00",
            hire_id=ids["hire_id"],
            site_id=ids["site_id"],
            crew_id=ids["crew_id"],
        )
    assert caught.value.code == "induction_required"
    assert "Jo" in caught.value.message
    for member_id in ids["members"]:
        record_induction(
            db,
            actor=actor,
            site_id=ids["site_id"],
            member_id=member_id,
            inducted_on=date(2026, 3, 1),
            expires_on=date(2026, 12, 31),
            inducted_by="Site manager",
        )
    job = schedule_job(
        db,
        actor=actor,
        kind="inspect",
        scheduled_date=date(2026, 3, 3),
        start_time="08:00",
        end_time="10:00",
        hire_id=ids["hire_id"],
        site_id=ids["site_id"],
        crew_id=ids["crew_id"],
    )
    assert job["status"] == "scheduled"


def test_gate_applies_to_reschedule(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    _enable(db, actor)
    with pytest.raises(ConflictError):
        reschedule_job(
            db,
            actor=actor,
            job_id=ids["job_id"],
            scheduled_date=date(2026, 3, 4),
            start_time="08:00",
            end_time="16:00",
        )
