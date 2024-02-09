"""Compliance obligations: lifecycle, recurrence exactness, states."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.compliance import (
    cancel_obligation,
    complete_obligation,
    create_obligation,
    get_obligation,
    list_obligations,
)
from standfast.errors import StateError, ValidationError
from standfast.store import Database

AS_OF = date(2026, 12, 25)


def test_create_and_state_derivation(db: Database, actor: str) -> None:
    overdue = create_obligation(
        db,
        actor=actor,
        kind="insurance",
        title="Renew plant cover",
        owner="ops",
        due_on=date(2026, 12, 20),
        as_of=AS_OF,
    )
    assert overdue["reference"].startswith("CMP-")
    assert overdue["state"] == "overdue"
    assert overdue["days_remaining"] == -5
    soon = create_obligation(
        db,
        actor=actor,
        kind="policy_review",
        title="Review RAMS policy",
        owner="safety",
        due_on=date(2027, 1, 10),
        warning_days=30,
        as_of=AS_OF,
    )
    assert soon["state"] == "due_soon"
    far = create_obligation(
        db,
        actor=actor,
        kind="maintenance",
        title="Crane service",
        owner="workshop",
        due_on=date(2027, 6, 1),
        as_of=AS_OF,
    )
    assert far["state"] == "open"
    listed = list_obligations(db, status="open", as_of=AS_OF)
    assert [row["id"] for row in listed] == [overdue["id"], soon["id"], far["id"]]
    assert [row["id"] for row in list_obligations(db, owner="ops", as_of=AS_OF)] == [overdue["id"]]


def test_recurrence_spawns_next_from_due_date(db: Database, actor: str) -> None:
    created = create_obligation(
        db,
        actor=actor,
        kind="insurance",
        title="Renew plant cover",
        owner="ops",
        due_on=date(2027, 1, 31),
        recurrence_months=1,
        as_of=AS_OF,
    )
    completed = complete_obligation(
        db, actor=actor, obligation_id=created["id"], notes="renewed", as_of=date(2027, 2, 10)
    )
    assert completed["status"] == "completed"
    # 31 Jan + 1 month clamps to 28 Feb, from the due date even
    # though completion happened on 10 Feb.
    assert completed["next_obligation"]["due_on"] == "2027-02-28"
    assert completed["next_obligation"]["parent_obligation_id"] == created["id"]
    assert completed["next_obligation"]["status"] == "open"


def test_complete_without_recurrence_spawns_nothing(db: Database, actor: str) -> None:
    created = create_obligation(
        db,
        actor=actor,
        kind="inspection",
        title="Thorough examination",
        owner="ops",
        due_on=date(2027, 1, 5),
        as_of=AS_OF,
    )
    completed = complete_obligation(db, actor=actor, obligation_id=created["id"], as_of=AS_OF)
    assert completed["next_obligation"] is None
    with pytest.raises(StateError) as excinfo:
        complete_obligation(db, actor=actor, obligation_id=created["id"], as_of=AS_OF)
    assert excinfo.value.code == "compliance_not_open"


def test_cancel_requires_reason_and_open(db: Database, actor: str) -> None:
    created = create_obligation(
        db,
        actor=actor,
        kind="certification",
        title="First aid refresher",
        owner="hr",
        due_on=date(2027, 3, 1),
        as_of=AS_OF,
    )
    cancelled = cancel_obligation(
        db, actor=actor, obligation_id=created["id"], reason="member left", as_of=AS_OF
    )
    assert cancelled["state"] == "cancelled"
    with pytest.raises(StateError):
        cancel_obligation(db, actor=actor, obligation_id=created["id"], reason="again", as_of=AS_OF)
    assert get_obligation(db, created["id"], as_of=AS_OF)["cancel_reason"] == "member left"


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"kind": "tax"}, "obligation_kind_invalid"),
        ({"recurrence_months": 0}, "compliance_recurrence_invalid"),
        ({"warning_days": -1}, "compliance_warning_invalid"),
        ({"owner": "  "}, "text_blank"),
    ],
)
def test_create_refuses_bad_input(db: Database, actor: str, kwargs: dict, code: str) -> None:
    base = {
        "kind": "insurance",
        "title": "Renew",
        "owner": "ops",
        "due_on": date(2027, 1, 1),
    }
    with pytest.raises(ValidationError) as excinfo:
        create_obligation(db, actor=actor, **{**base, **kwargs})  # type: ignore[arg-type]
    assert excinfo.value.code == code
