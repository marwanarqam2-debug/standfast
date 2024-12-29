"""Portal edges: duplicate names, weekly cadence, due ordering."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.portal_packs import (
    create_pack,
    due_packs,
    generate_pack,
    list_packs,
    next_due,
    period_start,
)
from standfast.store import Database


def test_weekly_cadence() -> None:
    assert next_due("weekly", date(2026, 12, 1)) == date(2026, 12, 8)
    assert period_start("weekly", date(2026, 12, 8)) == date(2026, 12, 2)
    assert next_due("quarterly", date(2026, 11, 30)) == date(2027, 2, 28)


def test_duplicate_name_and_bad_customer(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    create_pack(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        name="Monthly",
        sections="hires",
        cadence="monthly",
        first_due_on=date(2027, 1, 1),
    )
    with pytest.raises(ConflictError):
        create_pack(
            db,
            actor=actor,
            customer_id=int(customer["id"]),
            name="Monthly",
            sections="balance",
            cadence="weekly",
            first_due_on=date(2027, 1, 1),
        )
    with pytest.raises(NotFoundError):
        create_pack(
            db,
            actor=actor,
            customer_id=999,
            name="Ghost",
            sections="hires",
            cadence="weekly",
            first_due_on=date(2027, 1, 1),
        )
    with pytest.raises(ValidationError):
        list_packs(db, status="bogus")


def test_due_ordering_and_weekly_generate(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    late = create_pack(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        name="Late",
        sections="balance",
        cadence="weekly",
        first_due_on=date(2026, 12, 1),
    )
    create_pack(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        name="Later",
        sections="balance",
        cadence="weekly",
        first_due_on=date(2026, 12, 5),
    )
    due = due_packs(db, as_of=date(2026, 12, 6))
    assert [pack["name"] for pack in due] == ["Late", "Later"]
    generated = generate_pack(
        db, actor=actor, pack_id=int(late["id"]), generated_on=date(2026, 12, 6)
    )
    # Schedule anchored: 1 Dec weekly -> 8 Dec, not generation + 7.
    assert generated["next_due_on"] == "2026-12-08"
    assert generated["section_counts"] == {"balance": 1}
