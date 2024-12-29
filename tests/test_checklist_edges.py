"""Checklist edges: incomplete completion, re-record, trend nulls."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.checklist_reports import trend_by_customer, trend_by_item, trend_by_site
from standfast.checklists import (
    add_item,
    complete_checklist,
    create_template,
    get_checklist,
    record_result,
    start_checklist,
)
from standfast.errors import StateError, ValidationError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.store import Database

DAY = date(2026, 12, 20)


@pytest.fixture
def hire_id(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=50)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 1),
        expected_end_date=date(2027, 1, 15),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    return int(hire["id"])


def started(db: Database, actor: str, hire_id: int) -> int:
    template = create_template(db, actor=actor, code="mini", name="Mini")
    add_item(db, actor=actor, template_id=int(template["id"]), prompt="Ties", severity="major")
    add_item(db, actor=actor, template_id=int(template["id"]), prompt="Tag", severity="minor")
    checklist = start_checklist(
        db, actor=actor, template_id=int(template["id"]), hire_id=hire_id, started_on=DAY
    )
    return int(checklist["id"])


def test_incomplete_completion_names_missing(db: Database, actor: str, hire_id: int) -> None:
    checklist_id = started(db, actor, hire_id)
    record_result(db, actor=actor, checklist_id=checklist_id, sequence=1, outcome="pass")
    with pytest.raises((StateError, ValidationError)) as excinfo:
        complete_checklist(db, actor=actor, checklist_id=checklist_id, completed_on=DAY)
    assert "2" in str(excinfo.value)


def test_rerecord_replaces_outcome(db: Database, actor: str, hire_id: int) -> None:
    checklist_id = started(db, actor, hire_id)
    record_result(db, actor=actor, checklist_id=checklist_id, sequence=1, outcome="fail")
    record_result(db, actor=actor, checklist_id=checklist_id, sequence=1, outcome="pass")
    record_result(db, actor=actor, checklist_id=checklist_id, sequence=2, outcome="na")
    done = complete_checklist(db, actor=actor, checklist_id=checklist_id, completed_on=DAY)
    assert done["result"] == "pass"
    shown = get_checklist(db, checklist_id)
    outcomes = {row["sequence"]: row["outcome"] for row in shown["results"]}
    assert outcomes == {1: "pass", 2: "na"}


def test_trend_nulls_without_completed(db: Database, actor: str) -> None:
    assert trend_by_item(db)["items"] == []
    assert trend_by_customer(db)["customers"] == []
    assert trend_by_site(db)["sites"] == []
