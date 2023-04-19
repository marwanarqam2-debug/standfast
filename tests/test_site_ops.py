"""Site operations: inductions, access, talks, diary, weather, snags."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, create_site
from standfast.errors import ConflictError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.jobs import schedule_job
from standfast.site_ops import (
    check_crew_inducted,
    induction_expiry_report,
    induction_gaps,
    list_inductions,
    record_induction,
    revoke_induction,
)
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew

DAY = date(2026, 3, 2)


def seed(db: Database, actor: str) -> dict:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000_000)
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="Tower A")
    crew = create_crew(db, actor=actor, name="Alpha")
    crew = add_crew_member(db, actor=actor, crew_id=int(crew["id"]), name="Jo")
    crew = add_crew_member(db, actor=actor, crew_id=int(crew["id"]), name="Sam")
    members = [int(member["id"]) for member in crew["members"]]
    create_component(
        db, actor=actor, sku="BOARD-225", name="Board", category="board", stock_total=100
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        site_id=int(site["id"]),
        start_date=DAY,
        expected_end_date=date(2026, 3, 30),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="BOARD-225", quantity=10)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    job = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=DAY,
        start_time="08:00",
        end_time="16:00",
        hire_id=int(hire["id"]),
        site_id=int(site["id"]),
        crew_id=int(crew["id"]),
    )
    return {
        "customer_id": int(customer["id"]),
        "site_id": int(site["id"]),
        "crew_id": int(crew["id"]),
        "members": members,
        "hire_id": int(hire["id"]),
        "job_id": int(job["id"]),
    }


def test_induction_lifecycle_and_gaps(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    induction = record_induction(
        db,
        actor=actor,
        site_id=ids["site_id"],
        member_id=ids["members"][0],
        inducted_on=date(2026, 1, 5),
        expires_on=date(2026, 7, 5),
        inducted_by="Site manager",
    )
    assert induction["state"] == "valid"
    with pytest.raises(ConflictError):
        record_induction(
            db,
            actor=actor,
            site_id=ids["site_id"],
            member_id=ids["members"][0],
            inducted_on=date(2026, 2, 1),
            expires_on=date(2026, 8, 1),
            inducted_by="Site manager",
        )
    check = check_crew_inducted(db, site_id=ids["site_id"], crew_id=ids["crew_id"], on_date=DAY)
    assert check["inducted"] is False
    assert [gap["member_name"] for gap in check["gaps"]] == ["Sam"]
    gaps = induction_gaps(
        db, site_id=ids["site_id"], member_ids=ids["members"], on_date=date(2026, 8, 1)
    )
    assert {gap["reason"] for gap in gaps} == {"induction expired", "never inducted for this site"}
    expiring = induction_expiry_report(db, as_of=date(2026, 6, 20), within_days=30)
    assert len(expiring) == 1
    revoked = revoke_induction(
        db,
        actor=actor,
        induction_id=int(induction["id"]),
        revoked_on=date(2026, 3, 3),
        reason="left site",
    )
    assert revoked["state"] == "revoked"
    assert list_inductions(db, site_id=ids["site_id"])[0]["state"] == "revoked"
