"""Weather reports: job risk, postponement, lost time."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, ValidationError
from standfast.jobs import schedule_job
from standfast.site_snags import record_weather_delay
from standfast.store import Database
from standfast.weather import record_weather
from standfast.weather_reports import (
    job_weather_risk,
    postponement_suggestion,
    weather_lost_time_report,
)

DAY = date(2026, 12, 28)


def _job(
    db: Database,
    actor: str,
    on: date = DAY,
    site_id: int | None = None,
    customer_id: int | None = None,
) -> dict:
    if customer_id is None:
        customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    return schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=on,
        start_time="08:00",
        end_time="16:00",
        site_id=site_id,
        customer_id=customer_id,
    )


def _forecast(db: Database, actor: str, on: date, wind: int, **kw: object) -> dict:
    return record_weather(
        db,
        actor=actor,
        kind="forecast",
        valid_date=on,
        condition="cloud",
        wind_kmh=wind,
        gust_kmh=wind + 10,
        **kw,  # type: ignore[arg-type]
    )


def test_job_risk_unknown_clear_at_risk(db: Database, actor: str) -> None:
    job = _job(db, actor)
    report = job_weather_risk(db, date_from=DAY, date_to=DAY)
    assert report["unknown"] == 1
    assert report["jobs"][0]["risk"] == "unknown"
    assert report["jobs"][0]["postponement"] is None

    _forecast(db, actor, DAY, 20)
    report = job_weather_risk(db, date_from=DAY, date_to=DAY)
    assert report["clear"] == 1

    _forecast(db, actor, DAY, 60)
    _forecast(db, actor, DAY + timedelta(days=2), 15)
    report = job_weather_risk(db, date_from=DAY, date_to=DAY)
    row = report["jobs"][0]
    assert row["job_id"] == job["id"]
    assert row["risk"] == "at_risk"
    assert row["height_work"] is True
    # Day +1 has no forecast: skipped, never assumed clear.
    assert row["postponement"]["date"] == (DAY + timedelta(days=2)).isoformat()
    assert row["postponement"]["days_later"] == 2


def test_postponement_none_when_horizon_breaches(db: Database, actor: str) -> None:
    job = _job(db, actor)
    _forecast(db, actor, DAY, 70)
    _forecast(db, actor, DAY + timedelta(days=1), 70)
    result = postponement_suggestion(db, job_id=int(job["id"]), horizon_days=1)
    assert result["risk"] == "at_risk"
    assert result["postponement"]["action"] == "none"
    with pytest.raises(ValidationError):
        postponement_suggestion(db, job_id=int(job["id"]), horizon_days=0)
    with pytest.raises(NotFoundError):
        postponement_suggestion(db, job_id=999)


def test_site_forecast_governs_site_job(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Tower")
    _job(db, actor, site_id=int(site["id"]), customer_id=int(customer["id"]))
    _forecast(db, actor, DAY, 70)
    _forecast(db, actor, DAY, 10, site_id=int(site["id"]))
    report = job_weather_risk(db, date_from=DAY, date_to=DAY)
    assert report["jobs"][0]["risk"] == "clear"


def test_lost_time_report(db: Database, actor: str) -> None:
    job = _job(db, actor)
    record_weather_delay(
        db, actor=actor, job_id=int(job["id"]), delay_date=DAY, condition="wind", lost_minutes=180
    )
    record_weather(
        db,
        actor=actor,
        kind="observation",
        valid_date=DAY,
        condition="storm",
        wind_kmh=65,
        gust_kmh=90,
        rain_mm=12,
    )
    record_weather(
        db,
        actor=actor,
        kind="observation",
        valid_date=DAY + timedelta(days=1),
        condition="clear",
        wind_kmh=10,
        gust_kmh=15,
    )
    report = weather_lost_time_report(db, date_from=DAY, date_to=DAY + timedelta(days=1))
    assert report["lost_minutes"] == 180
    assert report["jobs_affected"] == 1
    assert report["observation_days"] == 2
    assert report["breach_observation_days"] == 1
    assert len(report["breach_observations"][0]["breaches"]) == 4


def test_apply_postponement_moves_job(db: Database, actor: str) -> None:
    from standfast.weather_reports import apply_postponement

    job = _job(db, actor)
    _forecast(db, actor, DAY, 70)
    _forecast(db, actor, DAY + timedelta(days=3), 10)
    moved = apply_postponement(db, actor=actor, job_id=int(job["id"]))
    assert moved["scheduled_date"] == (DAY + timedelta(days=3)).isoformat()
    assert moved["postponed_from"] == DAY.isoformat()
    # now clear: applying again refuses rather than moving blindly
    with pytest.raises(ValidationError):
        apply_postponement(db, actor=actor, job_id=int(job["id"]))


def test_apply_postponement_no_clear_date(db: Database, actor: str) -> None:
    from standfast.weather_reports import apply_postponement

    job = _job(db, actor)
    _forecast(db, actor, DAY, 70)
    with pytest.raises(ValidationError) as raised:
        apply_postponement(db, actor=actor, job_id=int(job["id"]), horizon_days=2)
    assert raised.value.code == "weather_no_clear_date"


def test_weather_coverage_names_gaps(db: Database, actor: str) -> None:
    from standfast.weather_reports import weather_coverage

    _job(db, actor, on=DAY + timedelta(days=1))
    _forecast(db, actor, DAY, 70)
    result = weather_coverage(db, as_of=DAY, days=3)
    assert result["known_days"] == 1
    assert result["unknown_days"] == 2
    assert result["breach_days"] == 1
    assert result["coverage"][1]["jobs_scheduled"] == 1
    assert result["coverage"][1]["known"] is False
    assert result["exit_code"] == 1
