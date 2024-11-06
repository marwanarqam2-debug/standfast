"""Inspection checklists: templates, outcomes, defect auto-create."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer, create_site
from standfast.checklist_reports import trend_by_customer, trend_by_item, trend_by_site
from standfast.checklists import (
    abandon_checklist,
    add_item,
    complete_checklist,
    create_template,
    derive_result,
    get_checklist,
    get_template,
    install_standard_template,
    list_checklists,
    list_templates,
    record_result,
    retire_template,
    start_checklist,
)
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.store import Database

DAY = date(2026, 12, 20)


@pytest.fixture
def yard(db: Database, actor: str) -> dict:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    site = create_site(db, actor=actor, customer_id=customer["id"], name="Riverside")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=500)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer["id"],
        site_id=site["id"],
        start_date=date(2026, 12, 1),
        expected_end_date=date(2027, 1, 15),
    )
    add_line(db, actor=actor, hire_id=hire["id"], sku="TUBE-1", quantity=10)
    reserve_hire(db, actor=actor, hire_id=hire["id"])
    dispatch_hire(db, actor=actor, hire_id=hire["id"])
    return {"customer": customer, "site": site, "hire": hire}


def make_template(db: Database, actor: str) -> dict:
    template = create_template(db, actor=actor, code="weekly", name="Weekly")
    add_item(
        db, actor=actor, template_id=template["id"], prompt="Ties present", severity="critical"
    )
    add_item(db, actor=actor, template_id=template["id"], prompt="Boards sound", severity="major")
    add_item(db, actor=actor, template_id=template["id"], prompt="Tag legible", severity="minor")
    return get_template(db, int(template["id"]))


def test_template_lifecycle(db: Database, actor: str) -> None:
    template = make_template(db, actor)
    assert template["code"] == "WEEKLY"
    assert [item["sequence"] for item in template["items"]] == [1, 2, 3]
    with pytest.raises(ConflictError):
        create_template(db, actor=actor, code="WEEKLY", name="Again")
    assert [row["code"] for row in list_templates(db, status="active")] == ["WEEKLY"]
    retired = retire_template(db, actor=actor, template_id=int(template["id"]))
    assert retired["status"] == "retired"
    with pytest.raises(StateError):
        retire_template(db, actor=actor, template_id=int(template["id"]))
    with pytest.raises(StateError):
        add_item(db, actor=actor, template_id=int(template["id"]), prompt="Late")


def test_standard_template_idempotent(db: Database, actor: str) -> None:
    first = install_standard_template(db, actor=actor)
    second = install_standard_template(db, actor=actor)
    assert first["id"] == second["id"]
    assert len(first["items"]) == 10
    assert first["code"] == "STANDARD"


def test_derive_result() -> None:
    assert derive_result([("pass", "critical"), ("na", "major")]) == "pass"
    assert derive_result([("fail", "minor"), ("pass", "major")]) == "advisory"
    assert derive_result([("fail", "major")]) == "fail"
    assert derive_result([("fail", "critical"), ("fail", "minor")]) == "fail"


def test_complete_fail_creates_defects(db: Database, actor: str, yard: dict) -> None:
    template = make_template(db, actor)
    checklist = start_checklist(
        db,
        actor=actor,
        template_id=int(template["id"]),
        hire_id=int(yard["hire"]["id"]),
        started_on=DAY,
    )
    assert checklist["reference"] == "CHK-000001"
    checklist_id = int(checklist["id"])
    with pytest.raises(ValidationError) as raised:
        complete_checklist(db, actor=actor, checklist_id=checklist_id, completed_on=DAY)
    assert raised.value.code == "checklist_incomplete"
    record_result(
        db,
        actor=actor,
        checklist_id=checklist_id,
        sequence=1,
        outcome="fail",
        photo_path="/evidence/ties.jpg",
        notes="two ties missing",
    )
    record_result(db, actor=actor, checklist_id=checklist_id, sequence=2, outcome="pass")
    shown = record_result(db, actor=actor, checklist_id=checklist_id, sequence=3, outcome="fail")
    assert shown["answered"] == 3
    completed = complete_checklist(db, actor=actor, checklist_id=checklist_id, completed_on=DAY)
    assert completed["status"] == "completed"
    assert completed["result"] == "fail"
    inspection = completed["inspection"]
    assert inspection["result"] == "fail"
    assert inspection["next_due_date"] == "2026-12-27"
    assert len(inspection["defects"]) == 2
    severities = {defect["severity"] for defect in inspection["defects"]}
    assert severities == {"critical", "minor"}
    linked = [row for row in completed["results"] if row["outcome"] == "fail"]
    assert all(row["defect_id"] is not None for row in linked)
    assert linked[0]["photo_path"] == "/evidence/ties.jpg"
    with pytest.raises(StateError):
        record_result(db, actor=actor, checklist_id=checklist_id, sequence=1, outcome="pass")


def test_complete_pass_and_advisory(db: Database, actor: str, yard: dict) -> None:
    template = make_template(db, actor)
    for outcomes, expected in (
        (["pass", "pass", "na"], "pass"),
        (["pass", "pass", "fail"], "advisory"),
    ):
        checklist = start_checklist(
            db,
            actor=actor,
            template_id=int(template["id"]),
            hire_id=int(yard["hire"]["id"]),
            started_on=DAY,
        )
        for sequence, outcome in enumerate(outcomes, start=1):
            record_result(
                db,
                actor=actor,
                checklist_id=int(checklist["id"]),
                sequence=sequence,
                outcome=outcome,
            )
        completed = complete_checklist(
            db, actor=actor, checklist_id=int(checklist["id"]), completed_on=DAY
        )
        assert completed["result"] == expected
    assert len(list_checklists(db, status="completed")) == 2


def test_start_guards_and_abandon(db: Database, actor: str, yard: dict) -> None:
    empty = create_template(db, actor=actor, code="EMPTY", name="Empty")
    with pytest.raises(ValidationError) as raised:
        start_checklist(
            db,
            actor=actor,
            template_id=int(empty["id"]),
            hire_id=int(yard["hire"]["id"]),
            started_on=DAY,
        )
    assert raised.value.code == "checklist_template_empty"
    template = make_template(db, actor)
    checklist = start_checklist(
        db,
        actor=actor,
        template_id=int(template["id"]),
        hire_id=int(yard["hire"]["id"]),
        started_on=DAY,
    )
    with pytest.raises(ConflictError):
        add_item(db, actor=actor, template_id=int(template["id"]), prompt="New item")
    with pytest.raises(ValidationError):
        record_result(
            db, actor=actor, checklist_id=int(checklist["id"]), sequence=99, outcome="pass"
        )
    abandoned = abandon_checklist(
        db, actor=actor, checklist_id=int(checklist["id"]), reason="site closed"
    )
    assert abandoned["status"] == "abandoned"
    assert get_checklist(db, int(checklist["id"]))["notes"] == "site closed"


def test_trend_reports(db: Database, actor: str, yard: dict) -> None:
    template = make_template(db, actor)
    checklist = start_checklist(
        db,
        actor=actor,
        template_id=int(template["id"]),
        hire_id=int(yard["hire"]["id"]),
        started_on=DAY,
    )
    for sequence, outcome in ((1, "fail"), (2, "pass"), (3, "na")):
        record_result(
            db, actor=actor, checklist_id=int(checklist["id"]), sequence=sequence, outcome=outcome
        )
    complete_checklist(db, actor=actor, checklist_id=int(checklist["id"]), completed_on=DAY)
    items = trend_by_item(db)["items"]
    worst = items[0]
    assert worst["sequence"] == 1
    assert worst["failures"] == 1
    assert worst["failure_rate_bp"] == 10000
    customers = trend_by_customer(db)["customers"]
    assert customers[0]["customer_name"] == "Acme Builders"
    assert customers[0]["failures"] == 1
    sites = trend_by_site(db)["sites"]
    assert sites[0]["site_name"] == "Riverside"
    assert trend_by_item(db, since=date(2027, 1, 1))["items"] == []
