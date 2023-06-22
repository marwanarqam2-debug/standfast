"""Induction renewal, weather reschedule apply, toolbox attendance."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from tests.test_site_ops import DAY, seed

from standfast.errors import StateError, ValidationError
from standfast.site_ops import record_induction, renew_induction, revoke_induction
from standfast.site_snags import apply_weather_reschedule, raise_snag, record_weather_delay
from standfast.site_talks import record_toolbox_talk, toolbox_attendance_report
from standfast.store import Database


def test_renew_induction_no_gap(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    expiry = date.today() + timedelta(days=30)
    induction = record_induction(
        db,
        actor=actor,
        site_id=ids["site_id"],
        member_id=ids["members"][0],
        inducted_on=date.today() - timedelta(days=335),
        expires_on=expiry,
        inducted_by="Mgr",
    )
    renewed = renew_induction(
        db,
        actor=actor,
        induction_id=int(induction["id"]),
        expires_on=expiry + timedelta(days=365),
        inducted_by="Mgr",
    )
    assert renewed["inducted_on"] == (expiry + timedelta(days=1)).isoformat()
    with pytest.raises(ValidationError):
        renew_induction(
            db,
            actor=actor,
            induction_id=int(renewed["id"]),
            expires_on=expiry,
            inducted_by="Mgr",
        )
    revoke_induction(
        db,
        actor=actor,
        induction_id=int(induction["id"]),
        revoked_on=date.today(),
        reason="left",
    )
    with pytest.raises(StateError):
        renew_induction(
            db,
            actor=actor,
            induction_id=int(induction["id"]),
            expires_on=expiry + timedelta(days=730),
            inducted_by="Mgr",
        )


def test_apply_weather_reschedule_moves_job(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    delay = record_weather_delay(
        db, actor=actor, job_id=ids["job_id"], delay_date=DAY, condition="wind", lost_minutes=120
    )
    result = apply_weather_reschedule(db, actor=actor, delay_id=int(delay["id"]))
    assert result["suggestion"]["action"] == "extend_day"
    assert result["job"]["end_time"] == "18:00"
    assert result["job"]["scheduled_date"] == DAY.isoformat()


def test_toolbox_attendance_includes_absent(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    record_toolbox_talk(
        db,
        actor=actor,
        held_on=DAY,
        topic="Working at height",
        presenter="Jo",
        attendee_member_ids=[ids["members"][0]],
        site_id=ids["site_id"],
    )
    rows = toolbox_attendance_report(db, date_from=date(2026, 3, 1), date_to=date(2026, 3, 31))
    by_name = {row["member_name"]: row for row in rows}
    assert by_name["Jo"]["talks_attended"] == 1
    assert by_name["Sam"]["talks_attended"] == 0
    assert rows[0]["member_name"] == "Sam"  # absent first: the point of the report
    with pytest.raises(ValidationError):
        toolbox_attendance_report(db, date_from=date(2026, 3, 31), date_to=date(2026, 3, 1))


def test_snag_ageing_buckets(db: Database, actor: str) -> None:
    from standfast.site_snags import snag_report

    ids = seed(db, actor)
    raise_snag(db, actor=actor, hire_id=ids["hire_id"], title="Old", raised_on=date(2026, 1, 1))
    raise_snag(db, actor=actor, hire_id=ids["hire_id"], title="New", raised_on=DAY)
    report = snag_report(db, as_of=DAY)
    assert report["open_ageing"] == {"0_7_days": 1, "8_30_days": 0, "over_30_days": 1}
