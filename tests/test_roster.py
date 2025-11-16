"""Rostering: patterns, periods, assignments, rotation, publish."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.roster import (
    apply_rotation,
    assign_day,
    create_pattern,
    create_period,
    get_period,
    list_patterns,
    publish_period,
    remove_assignment,
)
from standfast.roster_reports import roster_fairness, validate_period
from standfast.settings import set_setting
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew, list_members

MON = date(2027, 1, 4)  # a Monday
SUN = date(2027, 1, 10)


def _setup(db: Database, actor: str) -> tuple[int, int, int]:
    crew = create_crew(db, actor=actor, name="Crew A")
    add_crew_member(db, actor=actor, crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2000)
    member = list_members(db, crew_id=int(crew["id"]))[0]
    pattern = create_pattern(
        db,
        actor=actor,
        code="day",
        name="Day shift",
        start_time="07:00",
        end_time="17:00",
        break_minutes=60,
    )
    period = create_period(db, actor=actor, name="Week 1", starts_on=MON, ends_on=SUN)
    return int(member["id"]), int(pattern["id"]), int(period["id"])


def test_pattern_minutes_and_validation(db: Database, actor: str) -> None:
    pattern = create_pattern(
        db,
        actor=actor,
        code="day",
        name="Day",
        start_time="07:00",
        end_time="17:00",
        break_minutes=60,
    )
    assert pattern["code"] == "DAY"
    assert pattern["working_minutes"] == 540
    assert list_patterns(db)[0]["working_minutes"] == 540
    with pytest.raises(ValidationError):
        create_pattern(
            db,
            actor=actor,
            code="BAD",
            name="Bad",
            start_time="17:00",
            end_time="07:00",
        )
    with pytest.raises(ValidationError):
        create_pattern(
            db,
            actor=actor,
            code="ALLBREAK",
            name="Break",
            start_time="07:00",
            end_time="08:00",
            break_minutes=60,
        )


def test_assign_and_remove(db: Database, actor: str) -> None:
    member_id, pattern_id, period_id = _setup(db, actor)
    assignment = assign_day(
        db,
        actor=actor,
        period_id=period_id,
        member_id=member_id,
        work_date=MON,
        pattern_id=pattern_id,
    )
    assert assignment["kind"] == "work"
    with pytest.raises(ConflictError):
        assign_day(
            db,
            actor=actor,
            period_id=period_id,
            member_id=member_id,
            work_date=MON,
            rest=True,
        )
    with pytest.raises(ValidationError):
        assign_day(
            db,
            actor=actor,
            period_id=period_id,
            member_id=member_id,
            work_date=date(2027, 1, 11),
            rest=True,
        )
    removed = remove_assignment(db, actor=actor, assignment_id=int(assignment["id"]))
    assert removed["removed_assignment_id"] == int(assignment["id"])
    assign_day(
        db,
        actor=actor,
        period_id=period_id,
        member_id=member_id,
        work_date=MON,
        rest=True,
    )
    period = get_period(db, period_id)
    assert period["assignment_count"] == 1
    assert period["assignments"][0]["working_minutes"] == 0


def test_rotation_fills_cycle_atomically(db: Database, actor: str) -> None:
    member_id, pattern_id, period_id = _setup(db, actor)
    result = apply_rotation(
        db,
        actor=actor,
        period_id=period_id,
        member_id=member_id,
        pattern_id=pattern_id,
        starts_on=MON,
        work_days=5,
        rest_days=2,
    )
    assert result["assignments_created"] == 7
    assert result["work_assignments"] == 5
    assert result["rest_assignments"] == 2
    with pytest.raises(ConflictError):
        apply_rotation(
            db,
            actor=actor,
            period_id=period_id,
            member_id=member_id,
            pattern_id=pattern_id,
            starts_on=MON,
            work_days=1,
            rest_days=0,
        )


def test_validate_rest_rules(db: Database, actor: str) -> None:
    member_id, pattern_id, period_id = _setup(db, actor)
    apply_rotation(
        db,
        actor=actor,
        period_id=period_id,
        member_id=member_id,
        pattern_id=pattern_id,
        starts_on=MON,
        work_days=7,
        rest_days=0,
    )
    report = validate_period(db, period_id)
    kinds = {v["kind"] for v in report["violations"]}
    assert kinds == {"max_consecutive_days", "min_rest_days_per_week", "weekly_cap_minutes"}
    consecutive = next(v for v in report["violations"] if v["kind"] == "max_consecutive_days")
    assert consecutive["observed"] == 7
    assert consecutive["limit"] == 6
    # relaxing the settings clears the violations: rules are data
    set_setting(db, actor=actor, key="roster.max_consecutive_days", value=7)
    set_setting(db, actor=actor, key="roster.min_rest_days_per_week", value=0)
    set_setting(db, actor=actor, key="labour.weekly_cap_minutes", value=4000)
    assert validate_period(db, period_id)["violations"] == []


def test_publish_segregated_and_checked(db: Database, actor: str) -> None:
    member_id, pattern_id, period_id = _setup(db, actor)
    apply_rotation(
        db,
        actor=actor,
        period_id=period_id,
        member_id=member_id,
        pattern_id=pattern_id,
        starts_on=MON,
        work_days=7,
        rest_days=0,
    )
    with pytest.raises(StateError) as exc:
        publish_period(db, actor="pat", period_id=period_id, published_on=MON)
    assert exc.value.code == "roster_rest_violations"
    # fix: swap Sunday to rest
    period = get_period(db, period_id)
    sunday = next(a for a in period["assignments"] if a["work_date"] == "2027-01-10")
    remove_assignment(db, actor=actor, assignment_id=int(sunday["id"]))
    assign_day(
        db,
        actor=actor,
        period_id=period_id,
        member_id=member_id,
        work_date=SUN,
        rest=True,
    )
    with pytest.raises(ConflictError):
        publish_period(db, actor=actor, period_id=period_id, published_on=MON)
    published = publish_period(db, actor="pat", period_id=period_id, published_on=MON)
    assert published["status"] == "published"
    with pytest.raises(StateError):
        assign_day(
            db,
            actor=actor,
            period_id=period_id,
            member_id=member_id,
            work_date=MON,
            rest=True,
        )


def test_fairness_exact_shares(db: Database, actor: str) -> None:
    member_id, pattern_id, period_id = _setup(db, actor)
    with db.read() as conn:
        crew = conn.execute("SELECT id FROM crews WHERE name = 'Crew A'").fetchone()
    add_crew_member(db, actor=actor, crew_id=int(crew[0]), name="Kim", hourly_rate_cents=2000)
    other = next(m for m in list_members(db, crew_id=int(crew[0])) if m["name"] == "Kim")
    apply_rotation(
        db,
        actor=actor,
        period_id=period_id,
        member_id=member_id,
        pattern_id=pattern_id,
        starts_on=MON,
        work_days=5,
        rest_days=2,
    )
    apply_rotation(
        db,
        actor=actor,
        period_id=period_id,
        member_id=int(other["id"]),
        pattern_id=pattern_id,
        starts_on=MON,
        work_days=3,
        rest_days=4,
    )
    fairness = roster_fairness(db, period_id)
    assert fairness["member_count"] == 2
    assert fairness["total_working_minutes"] == 8 * 540
    by_name = {m["member_name"]: m for m in fairness["members"]}
    assert by_name["Jo"]["share_bp"] == 6250
    assert by_name["Kim"]["share_bp"] == 3750
    assert by_name["Jo"]["deviation_from_mean_bp"] == 2500
    assert by_name["Kim"]["deviation_from_mean_bp"] == -2500
    assert fairness["range_working_minutes"] == 2 * 540


def test_pattern_validation_and_retire(db: Database, actor: str) -> None:
    import pytest

    from standfast.errors import ConflictError, NotFoundError, ValidationError
    from standfast.roster_patterns import list_patterns, retire_pattern

    with pytest.raises(ValidationError):
        create_pattern(
            db, actor=actor, code="bad code!", name="Bad", start_time="07:00", end_time="17:00"
        )
    with pytest.raises(ValidationError):
        create_pattern(
            db,
            actor=actor,
            code="NEG",
            name="Neg",
            start_time="07:00",
            end_time="17:00",
            break_minutes=-1,
        )
    with pytest.raises(ValidationError):
        create_pattern(
            db,
            actor=actor,
            code="ALLBREAK",
            name="All break",
            start_time="07:00",
            end_time="08:00",
            break_minutes=60,
        )
    pattern = create_pattern(
        db,
        actor=actor,
        code="DAY",
        name="Day",
        start_time="07:00",
        end_time="17:00",
        break_minutes=30,
    )
    assert pattern["working_minutes"] == 570
    with pytest.raises(ConflictError):
        create_pattern(
            db, actor=actor, code="day", name="Again", start_time="07:00", end_time="17:00"
        )
    assert [p["code"] for p in list_patterns(db, status="active")] == ["DAY"]
    retired = retire_pattern(db, actor=actor, pattern_id=int(pattern["id"]))
    assert retired["status"] == "retired"
    assert list_patterns(db, status="active") == []
    with pytest.raises(NotFoundError):
        retire_pattern(db, actor=actor, pattern_id=999)


def test_period_edges_and_archive(db: Database, actor: str) -> None:
    from datetime import timedelta

    from standfast.errors import NotFoundError
    from standfast.roster import archive_period, list_periods

    with pytest.raises(ValidationError):
        create_period(
            db, actor=actor, name="Too long", starts_on=MON, ends_on=MON + timedelta(days=92)
        )
    with pytest.raises(NotFoundError):
        get_period(db, 999)
    period = create_period(db, actor=actor, name="Week 1", starts_on=MON, ends_on=SUN)
    assert [p["reference"] for p in list_periods(db, status="draft")] == [period["reference"]]
    archived = archive_period(
        db, actor=actor, period_id=int(period["id"]), archived_on=date(2027, 1, 11)
    )
    assert archived["status"] == "archived"
    with pytest.raises(StateError):
        archive_period(db, actor=actor, period_id=int(period["id"]), archived_on=date(2027, 1, 12))


def test_assignment_edges(db: Database, actor: str) -> None:
    from standfast.errors import NotFoundError

    period_id, member_id, pattern_id = _setup(db, actor)
    with pytest.raises(ValidationError):
        assign_day(db, actor=actor, period_id=period_id, member_id=member_id, work_date=MON)
    with pytest.raises(ValidationError):
        assign_day(
            db,
            actor=actor,
            period_id=period_id,
            member_id=member_id,
            work_date=MON,
            pattern_id=pattern_id,
            rest=True,
        )
    with pytest.raises(NotFoundError):
        remove_assignment(db, actor=actor, assignment_id=999)
    with pytest.raises(ValidationError):
        apply_rotation(
            db,
            actor=actor,
            period_id=period_id,
            member_id=member_id,
            pattern_id=pattern_id,
            starts_on=MON,
            work_days=0,
            rest_days=1,
        )
