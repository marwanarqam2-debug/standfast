"""Weather delays and snagging lifecycle."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_site_ops import DAY, seed

from standfast.errors import ConflictError, ValidationError
from standfast.site_snags import (
    list_snags,
    list_weather_delays,
    raise_snag,
    record_weather_delay,
    rectify_snag,
    reject_snag,
    reopen_snag,
    snag_report,
    start_snag,
    verify_snag,
    weather_delay_report,
)
from standfast.store import Database


def test_weather_delay_suggestion_and_report(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    delay = record_weather_delay(
        db,
        actor=actor,
        job_id=ids["job_id"],
        delay_date=DAY,
        condition="wind",
        lost_minutes=120,
    )
    assert delay["reschedule_suggestion"]["action"] == "extend_day"
    assert delay["reschedule_suggestion"]["end_time"] == "18:00"
    big = record_weather_delay(
        db,
        actor=actor,
        job_id=ids["job_id"],
        delay_date=DAY,
        condition="rain",
        lost_minutes=600,
    )
    assert big["reschedule_suggestion"]["action"] == "move_day"
    report = weather_delay_report(db, date_from=DAY, date_to=DAY)
    assert report["lost_minutes"] == 720
    assert report["jobs_affected"] == 1
    assert len(list_weather_delays(db, job_id=ids["job_id"])) == 2
    with pytest.raises(ValidationError):
        record_weather_delay(
            db,
            actor=actor,
            job_id=ids["job_id"],
            delay_date=DAY,
            condition="wind",
            lost_minutes=0,
        )


def test_snag_lifecycle_segregated(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    snag = raise_snag(
        db,
        actor=actor,
        hire_id=ids["hire_id"],
        title="Toe board missing",
        raised_on=DAY,
        severity="major",
        due_on=date(2026, 3, 5),
    )
    assert snag["reference"] == "SNG-000001"
    assert snag["status"] == "open"
    start_snag(db, actor=actor, snag_id=int(snag["id"]), on_date=DAY)
    rectified = rectify_snag(
        db, actor="jo", snag_id=int(snag["id"]), on_date=date(2026, 3, 3), notes="fitted"
    )
    assert rectified["status"] == "rectified"
    with pytest.raises(ConflictError):
        verify_snag(db, actor="jo", snag_id=int(snag["id"]), on_date=date(2026, 3, 4))
    verified = verify_snag(db, actor="pat", snag_id=int(snag["id"]), on_date=date(2026, 3, 4))
    assert verified["status"] == "verified"
    reopened = reopen_snag(db, actor=actor, snag_id=int(snag["id"]), on_date=date(2026, 3, 5))
    assert reopened["status"] == "open"
    assert reopened["rectified_by"] is None
    rejected = reject_snag(
        db,
        actor=actor,
        snag_id=int(snag["id"]),
        on_date=date(2026, 3, 6),
        reason="not our scaffold",
    )
    assert rejected["status"] == "rejected"
    report = snag_report(db, as_of=date(2026, 3, 6))
    assert report["by_status"]["rejected"] == 1
    assert len(list_snags(db, hire_id=ids["hire_id"])) == 1
