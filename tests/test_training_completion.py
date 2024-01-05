"""Session completion and the training matrix."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_training_bookings import TODAY, members, session
from tests.test_training_courses import course

from standfast.certification_types import install_standard_requirements
from standfast.certifications import grant_certification
from standfast.errors import StateError, ValidationError
from standfast.settings import set_setting
from standfast.store import Database
from standfast.training import list_training
from standfast.training_bookings import book_member
from standfast.training_completion import complete_session
from standfast.training_courses import schedule_session
from standfast.training_matrix import session_fill_report, training_matrix


def booked_session(db: Database, actor: str) -> tuple[int, list[int]]:
    install_standard_requirements(db, actor=actor)
    ids = members(db, actor)
    course(
        db,
        actor,
        certification_code="working_at_height",
        validity_months=36,
        provider="HeightSafe",
    )
    row = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=2,
    )
    session_id = int(row["id"])
    for member_id in ids:
        book_member(db, actor=actor, session_id=session_id, member_id=member_id, today=TODAY)
    return session_id, ids


def test_complete_writes_records_and_grants_on_request(db: Database, actor: str) -> None:
    session_id, (jo, kim, _lee) = booked_session(db, actor)
    result = complete_session(
        db,
        actor=actor,
        session_id=session_id,
        results={jo: "pass", kim: "fail"},
        grant_certifications=True,
    )
    assert result["status"] == "completed"
    assert result["waitlist_not_admitted"] == 1
    outcomes = {o["member_id"]: o for o in result["outcomes"]}
    assert outcomes[jo]["certification_id"] is not None
    assert outcomes[kim]["certification_id"] is None
    records = list_training(db, member_id=jo)
    assert records[0]["result"] == "pass"
    assert records[0]["expires_on"] == "2029-03-01"
    assert records[0]["reference"] == f"session:{session_id}"
    with pytest.raises(StateError):
        complete_session(db, actor=actor, session_id=session_id, results={jo: "pass", kim: "pass"})


def test_complete_without_grant_flag_grants_nothing(db: Database, actor: str) -> None:
    session_id, (jo, kim, _) = booked_session(db, actor)
    result = complete_session(
        db, actor=actor, session_id=session_id, results={jo: "pass", kim: "no_show"}
    )
    outcomes = {o["member_id"]: o for o in result["outcomes"]}
    assert outcomes[jo]["certification_id"] is None
    assert outcomes[jo]["training_record_id"] is not None
    assert outcomes[kim]["training_record_id"] is None


def test_complete_results_must_match_booked(db: Database, actor: str) -> None:
    session_id, (jo, kim, lee) = booked_session(db, actor)
    with pytest.raises(ValidationError) as exc:
        complete_session(db, actor=actor, session_id=session_id, results={jo: "pass"})
    assert exc.value.code == "training_results_mismatch"
    with pytest.raises(ValidationError):
        complete_session(
            db,
            actor=actor,
            session_id=session_id,
            results={jo: "pass", kim: "pass", lee: "pass"},
        )
    with pytest.raises(ValidationError):
        complete_session(db, actor=actor, session_id=session_id, results={jo: "great", kim: "pass"})


def test_grant_without_certification_type_refused(db: Database, actor: str) -> None:
    jo, _, _ = members(db, actor)
    session_id = session(db, actor)
    book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    with pytest.raises(ValidationError) as exc:
        complete_session(
            db,
            actor=actor,
            session_id=session_id,
            results={jo: "pass"},
            grant_certifications=True,
        )
    assert exc.value.code == "training_no_certification_type"


def test_matrix_states(db: Database, actor: str) -> None:
    install_standard_requirements(db, actor=actor)
    jo, kim, _ = members(db, actor)
    grant_certification(
        db,
        actor=actor,
        member_id=jo,
        code="working_at_height",
        issued_on=date(2025, 1, 1),
        expires_on=date(2026, 4, 1),
    )
    grant_certification(
        db,
        actor=actor,
        member_id=kim,
        code="working_at_height",
        issued_on=date(2022, 1, 1),
        expires_on=date(2025, 1, 1),
    )
    matrix = training_matrix(db, as_of=date(2026, 2, 1), warning_days=90)
    by_name = {row["member_name"]: row for row in matrix["members"]}
    jo_cells = {c["code"]: c for c in by_name["Jo"]["cells"]}
    assert jo_cells["WORKING_AT_HEIGHT"]["state"] == "expiring"
    kim_cells = {c["code"]: c for c in by_name["Kim"]["cells"]}
    assert kim_cells["WORKING_AT_HEIGHT"]["state"] == "expired"
    assert matrix["summary"]["expiring"] >= 1
    assert matrix["summary"]["missing"] >= 1
    assert by_name["Jo"]["gaps"] >= 1


def test_session_fill_report(db: Database, actor: str) -> None:
    jo, _, _ = members(db, actor)
    session_id = session(db, actor, capacity=4)
    book_member(db, actor=actor, session_id=session_id, member_id=jo, today=TODAY)
    report = session_fill_report(db, from_date=TODAY)
    assert report["sessions"][0]["fill_basis_points"] == 2500
    assert report["sessions"][0]["waitlist_count"] == 0


def test_expiry_forecast_groups_and_booking_state(db: Database, actor: str) -> None:
    from standfast.training_matrix import expiry_forecast

    install_standard_requirements(db, actor=actor)
    jo, _kim, _ = members(db, actor)
    grant_certification(
        db,
        actor=actor,
        member_id=jo,
        code="working_at_height",
        issued_on=date(2025, 1, 1),
        expires_on=date(2026, 4, 1),
    )
    course(db, actor, certification_code="working_at_height")
    row = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=5,
    )
    book_member(db, actor=actor, session_id=int(row["id"]), member_id=jo, today=TODAY)
    forecast = expiry_forecast(db, as_of=date(2026, 2, 1), within_days=180)
    group = next(g for g in forecast["groups"] if g["code"] == "WORKING_AT_HEIGHT")
    by_name = {m["member_name"]: m for m in group["members"]}
    assert by_name["Jo"]["state"] == "expiring" and by_name["Jo"]["booked"] is True
    assert by_name["Kim"]["state"] == "missing" and by_name["Kim"]["booked"] is False
    assert forecast["unbooked"] >= 1


def test_matrix_warning_days_from_setting(db: Database, actor: str) -> None:
    install_standard_requirements(db, actor=actor)
    jo, _, _ = members(db, actor)
    grant_certification(
        db,
        actor=actor,
        member_id=jo,
        code="working_at_height",
        issued_on=date(2025, 1, 1),
        expires_on=date(2026, 4, 1),
    )
    set_setting(db, actor=actor, key="training.warning_days", value=30)
    matrix = training_matrix(db, as_of=date(2026, 2, 1))
    assert matrix["warning_days"] == 30
    jo_row = next(m for m in matrix["members"] if m["member_name"] == "Jo")
    cell = next(c for c in jo_row["cells"] if c["code"] == "WORKING_AT_HEIGHT")
    assert cell["state"] == "valid"
