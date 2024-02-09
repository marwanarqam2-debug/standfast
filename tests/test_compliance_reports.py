"""Compliance reports: calendar split, owners, kinds, months."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.compliance import create_obligation
from standfast.compliance_reports import (
    compliance_by_kind,
    compliance_by_owner,
    compliance_calendar,
    compliance_months,
)
from standfast.errors import ValidationError
from standfast.store import Database

AS_OF = date(2026, 12, 25)


def _seed(db: Database, actor: str) -> None:
    create_obligation(
        db,
        actor=actor,
        kind="insurance",
        title="Plant cover",
        owner="ops",
        due_on=date(2026, 12, 20),
        as_of=AS_OF,
    )
    create_obligation(
        db,
        actor=actor,
        kind="certification",
        title="Jo card",
        owner="ops",
        due_on=date(2027, 1, 5),
        as_of=AS_OF,
    )
    create_obligation(
        db,
        actor=actor,
        kind="policy_review",
        title="RAMS review",
        owner="safety",
        due_on=date(2027, 3, 1),
        as_of=AS_OF,
    )


def test_calendar_splits_states(db: Database, actor: str) -> None:
    _seed(db, actor)
    calendar = compliance_calendar(db, as_of=AS_OF)
    assert calendar["counts"] == {"overdue": 1, "due_soon": 1, "later": 1, "open": 3}
    assert calendar["overdue"][0]["title"] == "Plant cover"


def test_by_owner_and_kind(db: Database, actor: str) -> None:
    _seed(db, actor)
    owners = compliance_by_owner(db, as_of=AS_OF)
    assert owners[0]["owner"] == "ops"
    assert owners[0]["open_count"] == 2
    assert owners[0]["overdue_count"] == 1
    assert owners[0]["due_soon_count"] == 1
    assert owners[0]["next_due_on"] == "2026-12-20"
    kinds = {row["kind"]: row for row in compliance_by_kind(db, as_of=AS_OF)}
    assert kinds["insurance"]["overdue_count"] == 1
    assert kinds["policy_review"]["next_due_on"] == "2027-03-01"


def test_months_fill_empty_and_carry_overdue(db: Database, actor: str) -> None:
    _seed(db, actor)
    months = compliance_months(db, as_of=AS_OF, months=4)
    assert [row["month"] for row in months] == [
        "2026-12",
        "2027-01",
        "2027-02",
        "2027-03",
    ]
    assert [row["due_count"] for row in months] == [1, 1, 0, 1]
    assert months[1]["overdue_before_month"] == 1
    with pytest.raises(ValidationError) as excinfo:
        compliance_months(db, as_of=AS_OF, months=0)
    assert excinfo.value.code == "compliance_months_invalid"
