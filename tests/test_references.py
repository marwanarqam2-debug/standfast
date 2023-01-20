from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ValidationError
from standfast.hires import create_hire
from standfast.references import assign_reference
from standfast.store import Database


def test_assign_reference_stamps_and_refuses_unknown_table(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 16),
    )
    assert hire["reference"] == "SF-000001"
    with db.transaction() as conn, pytest.raises(ValidationError):
        assign_reference(conn, "customers; DROP TABLE hires", 1, "X")
