"""Permits: creation, context coherence, derived expiry."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.hires import create_hire
from standfast.jobs import schedule_job
from standfast.permits import (
    approve_permit,
    cancel_permit,
    create_permit,
    get_permit,
    list_permits,
    permit_expiry_report,
    revoke_permit,
)
from standfast.store import Database


def _setup(db: Database, actor: str) -> dict[str, int]:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Depot")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        site_id=int(site["id"]),
        start_date=date(2026, 2, 1),
        expected_end_date=date(2026, 3, 1),
    )
    return {
        "customer_id": int(customer["id"]),
        "site_id": int(site["id"]),
        "hire_id": int(hire["id"]),
    }


def test_create_permit_for_hire(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    row = create_permit(
        db,
        actor=actor,
        kind="working_at_height",
        issued_on=date(2026, 1, 20),
        expires_on=date(2026, 2, 20),
        hire_id=ids["hire_id"],
        external_reference="CLIENT-PTW-7",
        issued_by="Site manager",
    )
    assert row["reference"] == "PERMIT-000001"
    assert row["status"] == "pending"
    assert row["derived_status"] == "pending"
    assert row["hire_reference"] is not None
    assert get_permit(db, int(row["id"]))["external_reference"] == "CLIENT-PTW-7"


def test_permit_needs_context(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        create_permit(db, actor=actor, kind="hot_work", issued_on=date(2026, 1, 20))
    assert excinfo.value.code == "permit_context_required"


def test_permit_context_must_exist_and_agree(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    other = create_customer(db, actor=actor, name="Other Builders")
    other_site = create_site(db, actor=actor, customer_id=int(other["id"]), name="Elsewhere")
    with pytest.raises(NotFoundError):
        create_permit(db, actor=actor, kind="hot_work", issued_on=date(2026, 1, 20), hire_id=999)
    with pytest.raises(ValidationError) as excinfo:
        create_permit(
            db,
            actor=actor,
            kind="hot_work",
            issued_on=date(2026, 1, 20),
            hire_id=ids["hire_id"],
            site_id=int(other_site["id"]),
        )
    assert excinfo.value.code == "safety_context_mismatch"
    job = schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="10:00",
        customer_id=ids["customer_id"],
        site_id=ids["site_id"],
    )
    with pytest.raises(ValidationError):
        create_permit(
            db,
            actor=actor,
            kind="lifting",
            issued_on=date(2026, 1, 20),
            hire_id=ids["hire_id"],
            job_id=int(job["id"]),
        )


def test_permit_expiry_and_kind_validation(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    with pytest.raises(ValidationError):
        create_permit(
            db,
            actor=actor,
            kind="hot_work",
            issued_on=date(2026, 2, 1),
            expires_on=date(2026, 1, 1),
            site_id=ids["site_id"],
        )
    with pytest.raises(ValidationError):
        create_permit(
            db,
            actor=actor,
            kind="teleportation",
            issued_on=date(2026, 2, 1),
            site_id=ids["site_id"],
        )


def test_list_permits_filters(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    create_permit(
        db,
        actor=actor,
        kind="hot_work",
        issued_on=date(2026, 1, 20),
        site_id=ids["site_id"],
    )
    create_permit(
        db,
        actor=actor,
        kind="lifting",
        issued_on=date(2026, 1, 21),
        hire_id=ids["hire_id"],
    )
    assert len(list_permits(db)) == 2
    assert [p["kind"] for p in list_permits(db, site_id=ids["site_id"])] == ["hot_work"]
    assert [p["kind"] for p in list_permits(db, kind="lifting")] == ["lifting"]
    assert list_permits(db, status="approved") == []
    with pytest.raises(ValidationError):
        list_permits(db, status="shiny")


def _permit(db: Database, actor: str, ids: dict[str, int], **kwargs: object) -> dict:
    return create_permit(
        db,
        actor=actor,
        kind="hot_work",
        issued_on=date(2026, 1, 20),
        expires_on=date(2026, 2, 20),
        hire_id=ids["hire_id"],
        **kwargs,  # type: ignore[arg-type]
    )


def test_approve_permit_lifecycle(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    permit = _permit(db, actor, ids)
    with pytest.raises(ValidationError):
        approve_permit(db, actor=actor, permit_id=int(permit["id"]), approved_on=date(2026, 1, 1))
    with pytest.raises(StateError) as excinfo:
        approve_permit(db, actor=actor, permit_id=int(permit["id"]), approved_on=date(2026, 3, 1))
    assert excinfo.value.code == "permit_expired"
    approved = approve_permit(
        db, actor=actor, permit_id=int(permit["id"]), approved_on=date(2026, 1, 21)
    )
    assert approved["status"] == "approved"
    assert approved["approved_by"] == actor
    with pytest.raises(StateError):
        approve_permit(db, actor=actor, permit_id=int(permit["id"]))
    # Approved permits are revoked, not cancelled.
    with pytest.raises(StateError):
        cancel_permit(db, actor=actor, permit_id=int(permit["id"]), reason="changed")
    revoked = revoke_permit(
        db, actor=actor, permit_id=int(permit["id"]), reason="conditions changed"
    )
    assert revoked["status"] == "revoked"
    assert revoked["cancel_reason"] == "conditions changed"
    with pytest.raises(StateError):
        revoke_permit(db, actor=actor, permit_id=int(permit["id"]), reason="again")


def test_cancel_pending_permit(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    permit = _permit(db, actor, ids)
    cancelled = cancel_permit(db, actor=actor, permit_id=int(permit["id"]), reason="work postponed")
    assert cancelled["derived_status"] == "cancelled"


def test_derived_expired_status_and_report(db: Database, actor: str) -> None:
    ids = _setup(db, actor)
    permit = _permit(db, actor, ids)
    approve_permit(db, actor=actor, permit_id=int(permit["id"]), approved_on=date(2026, 1, 21))
    assert get_permit(db, int(permit["id"]), as_of=date(2026, 2, 20))["derived_status"] == (
        "approved"
    )
    assert get_permit(db, int(permit["id"]), as_of=date(2026, 2, 21))["derived_status"] == (
        "expired"
    )
    rows = permit_expiry_report(db, as_of=date(2026, 2, 1), within_days=30)
    assert [(r["reference"], r["derived_status"], r["days_remaining"]) for r in rows] == [
        ("PERMIT-000001", "expiring", 19)
    ]
    rows = permit_expiry_report(db, as_of=date(2026, 3, 1), within_days=30)
    assert rows[0]["derived_status"] == "expired"
    assert rows[0]["days_remaining"] == -9
    with pytest.raises(ValidationError):
        permit_expiry_report(db, within_days=-1)


def test_permit_required_job_cannot_start_without_cover(db: Database, actor: str) -> None:
    from standfast.jobs import schedule_job, start_job

    ids = _setup(db, actor)
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="12:00",
        customer_id=ids["customer_id"],
        site_id=ids["site_id"],
        hire_id=None,
        permit_required=True,
    )
    assert job["permit_required"] == 1
    with pytest.raises(StateError) as excinfo:
        start_job(db, actor=actor, job_id=int(job["id"]))
    assert excinfo.value.code == "job_permit_required"
    assert "no permit references" in excinfo.value.message
    # A site-only permit does not authorise the job.
    site_permit = create_permit(
        db,
        actor=actor,
        kind="working_at_height",
        issued_on=date(2026, 1, 20),
        expires_on=date(2026, 2, 20),
        site_id=ids["site_id"],
    )
    approve_permit(db, actor=actor, permit_id=int(site_permit["id"]), approved_on=date(2026, 1, 21))
    with pytest.raises(StateError):
        start_job(db, actor=actor, job_id=int(job["id"]))
    # A pending job permit names itself in the refusal; approving clears it.
    job_permit = create_permit(
        db,
        actor=actor,
        kind="working_at_height",
        issued_on=date(2026, 1, 20),
        expires_on=date(2026, 2, 20),
        job_id=int(job["id"]),
    )
    with pytest.raises(StateError) as excinfo:
        start_job(db, actor=actor, job_id=int(job["id"]))
    assert "PERMIT-000002 is pending" in excinfo.value.message
    approve_permit(db, actor=actor, permit_id=int(job_permit["id"]), approved_on=date(2026, 1, 21))
    assert start_job(db, actor=actor, job_id=int(job["id"]))["status"] == "in_progress"


def test_expired_permit_does_not_cover_start(db: Database, actor: str) -> None:
    from standfast.jobs import schedule_job, start_job

    ids = _setup(db, actor)
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 3, 2),
        start_time="08:00",
        end_time="12:00",
        customer_id=ids["customer_id"],
        site_id=ids["site_id"],
        permit_required=True,
    )
    permit = create_permit(
        db,
        actor=actor,
        kind="hot_work",
        issued_on=date(2026, 1, 20),
        expires_on=date(2026, 2, 20),
        job_id=int(job["id"]),
    )
    approve_permit(db, actor=actor, permit_id=int(permit["id"]), approved_on=date(2026, 1, 21))
    with pytest.raises(StateError) as excinfo:
        start_job(db, actor=actor, job_id=int(job["id"]))
    assert "is expired" in excinfo.value.message


def test_unflagged_job_starts_without_permit(db: Database, actor: str) -> None:
    from standfast.jobs import schedule_job, start_job

    ids = _setup(db, actor)
    job = schedule_job(
        db,
        actor=actor,
        kind="repair",
        scheduled_date=date(2026, 2, 2),
        start_time="08:00",
        end_time="12:00",
        customer_id=ids["customer_id"],
        site_id=ids["site_id"],
    )
    assert job["permit_required"] == 0
    assert start_job(db, actor=actor, job_id=int(job["id"]))["status"] == "in_progress"
