"""Customer service requests: SLA, workflow and conversion."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, create_site
from standfast.diary import get_job
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.hires import add_line, create_hire, dispatch_hire, get_hire, reserve_hire
from standfast.requests import (
    cancel_request,
    complete_request,
    convert_request,
    create_request,
    get_request,
    list_requests,
    reject_request,
    sla_days_for,
    triage_request,
)
from standfast.store import Database

DAY = date(2026, 12, 25)


@pytest.fixture
def yard(db: Database, actor: str) -> dict:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=customer["id"], name="Riverside")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=500,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer["id"],
        site_id=site["id"],
        start_date=date(2026, 12, 1),
        expected_end_date=date(2027, 1, 15),
    )
    add_line(db, actor=actor, hire_id=hire["id"], sku="TUBE-48-3M", quantity=10)
    reserve_hire(db, actor=actor, hire_id=hire["id"])
    dispatch_hire(db, actor=actor, hire_id=hire["id"])
    return {"customer": customer, "site": site, "hire": hire}


def test_sla_targets_by_kind_and_priority() -> None:
    assert sla_days_for("extend", "normal") == 2
    assert sla_days_for("repair", "urgent") == 2  # ceil(3/2)
    assert sla_days_for("inspection", "high") == 6  # ceil(7*3/4)
    assert sla_days_for("collection", "low") == 10
    assert sla_days_for("off_hire", "normal") == 5


def test_create_freezes_sla_and_reference(db: Database, actor: str, yard: dict) -> None:
    request = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="repair",
        title="Bent guardrail",
        hire_id=yard["hire"]["id"],
        priority="urgent",
        requested_on=DAY,
        requested_by="site agent",
    )
    assert request["reference"] == "REQ-000001"
    assert request["status"] == "new"
    assert request["sla_days"] == 2
    assert request["sla_due_on"] == "2026-12-27"
    assert request["site_id"] == yard["site"]["id"]  # inherited from hire
    assert request["sla_state"] == "within_sla"
    overdue = get_request(db, request["id"], as_of=date(2026, 12, 28))
    assert overdue["sla_state"] == "breached"
    assert overdue["days_to_sla"] == -1
    assert overdue["age_days"] == 3


def test_create_sla_override_and_validation(db: Database, actor: str, yard: dict) -> None:
    request = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="other",
        title="Quote for phase 2",
        requested_on=DAY,
        sla_days=0,
    )
    assert request["sla_due_on"] == "2026-12-25"
    with pytest.raises(ValidationError) as raised:
        create_request(
            db,
            actor=actor,
            customer_id=yard["customer"]["id"],
            kind="extend",
            title="Keep it longer",
            requested_on=DAY,
        )
    assert raised.value.code == "request_hire_required"
    with pytest.raises(ValidationError) as raised:
        create_request(
            db,
            actor=actor,
            customer_id=yard["customer"]["id"],
            kind="repair",
            title="Fix",
            requested_on=DAY,
            extend_to_date=date(2027, 2, 1),
        )
    assert raised.value.code == "request_extend_date_invalid"
    with pytest.raises(ValidationError) as raised:
        create_request(
            db,
            actor=actor,
            customer_id=yard["customer"]["id"],
            kind="repair",
            title="Fix",
            requested_on=DAY,
            sla_days=400,
        )
    assert raised.value.code == "sla_days_invalid"
    with pytest.raises(NotFoundError):
        create_request(
            db,
            actor=actor,
            customer_id=999,
            kind="repair",
            title="Fix",
            requested_on=DAY,
        )


def test_create_rejects_other_customers_hire(db: Database, actor: str, yard: dict) -> None:
    other = create_customer(db, actor=actor, name="Other Co")
    with pytest.raises(ValidationError) as raised:
        create_request(
            db,
            actor=actor,
            customer_id=other["id"],
            kind="repair",
            title="Fix",
            hire_id=yard["hire"]["id"],
            requested_on=DAY,
        )
    assert raised.value.code == "request_customer_mismatch"


def test_workflow_transitions(db: Database, actor: str, yard: dict) -> None:
    request = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="inspection",
        title="Weekly inspection",
        hire_id=yard["hire"]["id"],
        requested_on=DAY,
    )
    triaged = triage_request(db, actor=actor, request_id=request["id"])
    assert triaged["status"] == "triaged"
    assert triaged["triaged_by"] == actor
    with pytest.raises(StateError):
        triage_request(db, actor=actor, request_id=request["id"])
    done = complete_request(
        db,
        actor=actor,
        request_id=request["id"],
        completed_on=date(2026, 12, 30),
        outcome_notes="All sound",
    )
    assert done["status"] == "completed"
    assert done["sla_state"] == "met"  # due 2027-01-01
    with pytest.raises(StateError):
        cancel_request(db, actor=actor, request_id=request["id"], reason="too late")


def test_cancel_and_reject_need_reasons(db: Database, actor: str, yard: dict) -> None:
    first = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="collection",
        title="Collect boards",
        requested_on=DAY,
    )
    cancelled = cancel_request(db, actor=actor, request_id=first["id"], reason="Customer kept them")
    assert cancelled["status"] == "cancelled"
    assert cancelled["sla_state"] == "closed"
    second = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="other",
        title="Paint it pink",
        requested_on=DAY,
    )
    rejected = reject_request(
        db, actor=actor, request_id=second["id"], reason="Not a service we offer"
    )
    assert rejected["status"] == "rejected"
    with pytest.raises(ValidationError):
        cancel_request(db, actor=actor, request_id=second["id"], reason="  ")


def test_convert_repair_to_job(db: Database, actor: str, yard: dict) -> None:
    request = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="repair",
        title="Bent guardrail",
        hire_id=yard["hire"]["id"],
        requested_on=DAY,
    )
    triage_request(db, actor=actor, request_id=request["id"])
    converted = convert_request(
        db,
        actor=actor,
        request_id=request["id"],
        scheduled_date=date(2026, 12, 28),
    )
    assert converted["status"] == "scheduled"
    assert converted["scheduled_job_id"] is not None
    job = get_job(db, converted["scheduled_job_id"])
    assert job["kind"] == "repair"
    assert job["hire_id"] == yard["hire"]["id"]
    assert "REQ-000001" in job["notes"]
    with pytest.raises(StateError):
        convert_request(
            db,
            actor=actor,
            request_id=request["id"],
            scheduled_date=date(2026, 12, 29),
        )


def test_convert_off_hire_and_inspection_kinds(db: Database, actor: str, yard: dict) -> None:
    inspection = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="inspection",
        title="Inspect",
        hire_id=yard["hire"]["id"],
        requested_on=DAY,
    )
    converted = convert_request(
        db,
        actor=actor,
        request_id=inspection["id"],
        scheduled_date=date(2026, 12, 28),
    )
    assert get_job(db, converted["scheduled_job_id"])["kind"] == "inspect"
    off_hire = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="off_hire",
        title="Off-hire the lot",
        hire_id=yard["hire"]["id"],
        requested_on=DAY,
    )
    converted = convert_request(
        db,
        actor=actor,
        request_id=off_hire["id"],
        scheduled_date=date(2026, 12, 29),
    )
    assert get_job(db, converted["scheduled_job_id"])["kind"] == "dismantle"


def test_convert_extend_applies_variation(db: Database, actor: str, yard: dict) -> None:
    request = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="extend",
        title="Two more weeks",
        hire_id=yard["hire"]["id"],
        requested_on=DAY,
        extend_to_date=date(2027, 1, 29),
    )
    converted = convert_request(db, actor=actor, request_id=request["id"])
    assert converted["status"] == "completed"
    assert converted["converted_hire_id"] == yard["hire"]["id"]
    hire = get_hire(db, yard["hire"]["id"])
    assert hire["expected_end_date"] == "2027-01-29"


def test_convert_other_needs_job_kind(db: Database, actor: str, yard: dict) -> None:
    request = create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="other",
        title="Something",
        requested_on=DAY,
    )
    with pytest.raises(ValidationError) as raised:
        convert_request(
            db,
            actor=actor,
            request_id=request["id"],
            scheduled_date=date(2026, 12, 28),
        )
    assert raised.value.code == "request_job_kind_required"
    with pytest.raises(ValidationError) as raised:
        convert_request(db, actor=actor, request_id=request["id"], job_kind="repair")
    assert raised.value.code == "request_schedule_required"
    converted = convert_request(
        db,
        actor=actor,
        request_id=request["id"],
        scheduled_date=date(2026, 12, 28),
        job_kind="repair",
    )
    assert converted["status"] == "scheduled"


def test_list_filters_and_order(db: Database, actor: str, yard: dict) -> None:
    create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="inspection",
        title="Slow",
        requested_on=DAY,
    )
    create_request(
        db,
        actor=actor,
        customer_id=yard["customer"]["id"],
        kind="extend",
        title="Fast",
        hire_id=yard["hire"]["id"],
        requested_on=DAY,
        extend_to_date=date(2027, 1, 29),
    )
    rows = list_requests(db, as_of=DAY)
    assert [row["kind"] for row in rows] == ["extend", "inspection"]
    assert len(list_requests(db, status="new", as_of=DAY)) == 2
    assert list_requests(db, kind="repair", as_of=DAY) == []
    with pytest.raises(ValidationError):
        list_requests(db, status="bogus", as_of=DAY)
