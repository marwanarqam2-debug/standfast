"""Safety reports: expiring cards, incident rates and denominators."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.analytics.safety import expiring_certifications, incident_rate_report
from standfast.catalogue import create_customer, create_site
from standfast.certifications import grant_certification, revoke_certification
from standfast.errors import ValidationError
from standfast.incidents import record_incident
from standfast.jobs import complete_job, schedule_job, start_job
from standfast.store import Database
from standfast.workforce import create_crew


def _crew(db: Database, actor: str) -> tuple[int, dict[str, int]]:
    crew = create_crew(
        db,
        actor=actor,
        name="Alpha",
        members=[("Jo Mercer", "supervisor"), ("Pat Doyle", "scaffolder")],
    )
    return int(crew["id"]), {m["name"]: int(m["id"]) for m in crew["members"]}


def test_expiring_certifications_report(db: Database, actor: str) -> None:
    _, members = _crew(db, actor)
    grant_certification(
        db,
        actor=actor,
        member_id=members["Jo Mercer"],
        code="FIRST_AID",
        issued_on=date(2023, 2, 2),
    )  # expires 2026-02-01
    grant_certification(
        db,
        actor=actor,
        member_id=members["Pat Doyle"],
        code="SCAFFOLDER",
        issued_on=date(2026, 1, 1),
    )
    revoked = grant_certification(
        db,
        actor=actor,
        member_id=members["Pat Doyle"],
        code="FIRST_AID",
        issued_on=date(2023, 1, 1),
    )
    revoke_certification(
        db,
        actor=actor,
        certification_id=int(revoked["id"]),
        revoked_on=date(2026, 1, 1),
        reason="withdrawn",
    )
    rows = expiring_certifications(db, as_of=date(2026, 2, 10), within_days=90)
    assert [(r["member_name"], r["type_code"], r["status"], r["days_remaining"]) for r in rows] == [
        ("Jo Mercer", "FIRST_AID", "expired", -9)
    ]
    with pytest.raises(ValidationError):
        expiring_certifications(db, within_days=-1)


def _completed_job(db: Database, actor: str, crew_id: int, on: date) -> None:
    customer = create_customer(db, actor=actor, name=f"Customer {on.isoformat()}")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=on,
        start_time="08:00",
        end_time="12:00",
        customer_id=int(customer["id"]),
        site_id=int(site["id"]),
        crew_id=crew_id,
    )
    start_job(db, actor=actor, job_id=int(job["id"]))
    complete_job(db, actor=actor, job_id=int(job["id"]))


def test_incident_rate_with_crew_hours_denominator(db: Database, actor: str) -> None:
    crew_id, _ = _crew(db, actor)
    # Two completed 4-hour jobs with a 2-person crew = 16 crew-hours.
    _completed_job(db, actor, crew_id, date(2026, 2, 2))
    _completed_job(db, actor, crew_id, date(2026, 2, 3))
    record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 2, 2),
        severity="near_miss",
        description="Dropped coupler",
        reported_by="Jo Mercer",
        reported_on=date(2026, 2, 2),
    )
    record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 2, 3),
        severity="moderate",
        description="Sprained ankle",
        reported_by="Jo Mercer",
        reported_on=date(2026, 2, 3),
        lost_time=True,
        lost_days=3,
    )
    record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 3, 1),
        severity="minor",
        description="Outside period",
        reported_by="Jo Mercer",
        reported_on=date(2026, 3, 1),
    )
    report = incident_rate_report(db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28))
    assert report["total_incidents"] == 2
    assert report["by_severity"]["near_miss"] == 1
    assert report["by_severity"]["moderate"] == 1
    assert report["by_month"] == [{"month": "2026-02", "total": 2, "lost_time": 1}]
    assert report["lost_time_incidents"] == 1
    assert report["lost_days"] == 3
    assert report["crew_hours"] == 16.0
    # 2 / 16 * 100000 and 1 / 16 * 100000.
    assert report["all_incidents_per_100k_crew_hours"] == 12500.0
    assert report["lost_time_per_100k_crew_hours"] == 6250.0
    assert "diary duration" in report["denominator"]


def test_incident_rate_without_denominator_is_honest(db: Database, actor: str) -> None:
    record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 2, 2),
        severity="minor",
        description="Cut hand",
        reported_by="Jo Mercer",
        reported_on=date(2026, 2, 2),
    )
    report = incident_rate_report(db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28))
    assert report["total_incidents"] == 1
    assert report["crew_hours"] == 0.0
    assert report["all_incidents_per_100k_crew_hours"] is None
    assert report["lost_time_per_100k_crew_hours"] is None
    assert "no crew-hours denominator" in report["denominator"]
    with pytest.raises(ValidationError):
        incident_rate_report(db, date_from=date(2026, 3, 1), date_to=date(2026, 2, 1))
