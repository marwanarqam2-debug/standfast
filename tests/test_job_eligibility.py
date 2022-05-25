"""Eligibility wired into the diary: schedule refuses, existing jobs stay."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.certification_types import install_standard_requirements
from standfast.certifications import grant_certification
from standfast.errors import ConflictError
from standfast.jobs import reschedule_job, schedule_job, start_job
from standfast.store import Database
from standfast.workforce import create_crew


def _setup(db: Database, actor: str) -> tuple[int, int, dict[str, int]]:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    crew = create_crew(
        db,
        actor=actor,
        name="Alpha",
        members=[("Jo Mercer", "supervisor"), ("Pat Doyle", "scaffolder")],
    )
    return (
        int(site["id"]),
        int(crew["id"]),
        {m["name"]: int(m["id"]) for m in crew["members"]},
    )


def test_schedule_refuses_ineligible_crew_naming_gaps(db: Database, actor: str) -> None:
    site_id, crew_id, members = _setup(db, actor)
    install_standard_requirements(db, actor=actor)
    # A deliver job needs a carded driver; this crew has none, but also
    # no driver role, so use erect via a hire-free kind: repair.
    with pytest.raises(ConflictError) as excinfo:
        schedule_job(
            db,
            actor=actor,
            kind="repair",
            scheduled_date=date(2026, 2, 2),
            start_time="08:00",
            end_time="12:00",
            customer_id=1,
            site_id=site_id,
            crew_id=crew_id,
        )
    assert excinfo.value.code == "crew_not_eligible"
    assert "Jo Mercer (supervisor) lacks SCAFFOLDER" in excinfo.value.message
    assert "Pat Doyle (scaffolder) lacks WORKING_AT_HEIGHT" in excinfo.value.message
    for member_id in members.values():
        for code in ("SCAFFOLDER", "WORKING_AT_HEIGHT"):
            grant_certification(
                db, actor=actor, member_id=member_id, code=code, issued_on=date(2026, 1, 1)
            )
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="12:00",
        customer_id=1,
        site_id=site_id,
        crew_id=crew_id,
    )
    assert job["status"] == "scheduled"


def test_existing_job_grandfathered_when_matrix_installed(db: Database, actor: str) -> None:
    site_id, crew_id, _ = _setup(db, actor)
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="12:00",
        customer_id=1,
        site_id=site_id,
        crew_id=crew_id,
    )
    install_standard_requirements(db, actor=actor)
    # Starting the grandfathered job is not re-checked.
    started = start_job(db, actor=actor, job_id=int(job["id"]))
    assert started["status"] == "in_progress"


def test_reschedule_rechecks_eligibility_on_new_date(db: Database, actor: str) -> None:
    site_id, crew_id, members = _setup(db, actor)
    install_standard_requirements(db, actor=actor)
    for member_id in members.values():
        for code in ("SCAFFOLDER", "WORKING_AT_HEIGHT"):
            grant_certification(
                db,
                actor=actor,
                member_id=member_id,
                code=code,
                issued_on=date(2023, 2, 2),
                expires_on=date(2026, 2, 1),
            )
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 2, 1),
        start_time="08:00",
        end_time="12:00",
        customer_id=1,
        site_id=site_id,
        crew_id=crew_id,
    )
    # Moving past the cards' expiry is refused, naming the expired gaps.
    with pytest.raises(ConflictError) as excinfo:
        reschedule_job(
            db,
            actor=actor,
            job_id=int(job["id"]),
            scheduled_date=date(2026, 2, 2),
            start_time="08:00",
            end_time="12:00",
        )
    assert excinfo.value.code == "crew_not_eligible"
    assert "expired 2026-02-01" in excinfo.value.message
    # Moving within validity is fine.
    moved = reschedule_job(
        db,
        actor=actor,
        job_id=int(job["id"]),
        scheduled_date=date(2026, 1, 30),
        start_time="09:00",
        end_time="13:00",
    )
    assert moved["scheduled_date"] == "2026-01-30"
