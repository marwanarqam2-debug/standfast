"""Site access items lifecycle."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_site_ops import DAY, seed

from standfast.errors import ConflictError, StateError
from standfast.site_access import (
    access_overdue_report,
    issue_access_item,
    register_access_item,
    report_access_lost,
    return_access_item,
)
from standfast.store import Database


def test_access_item_lifecycle(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    item = register_access_item(
        db, actor=actor, site_id=ids["site_id"], kind="key", label="Gate key 3"
    )
    assert item["state"] == "held"
    issued = issue_access_item(
        db,
        actor=actor,
        item_id=int(item["id"]),
        member_id=ids["members"][0],
        issued_on=DAY,
        due_back_on=date(2026, 3, 6),
    )
    assert issued["state"] == "issued"
    with pytest.raises(ConflictError):
        issue_access_item(
            db,
            actor=actor,
            item_id=int(item["id"]),
            member_id=ids["members"][1],
            issued_on=DAY,
        )
    overdue = access_overdue_report(db, as_of=date(2026, 3, 7))
    assert [row["label"] for row in overdue] == ["Gate key 3"]
    returned = return_access_item(
        db, actor=actor, item_id=int(item["id"]), returned_on=date(2026, 3, 7)
    )
    assert returned["state"] == "returned"
    with pytest.raises(StateError):
        report_access_lost(
            db, actor=actor, item_id=int(item["id"]), lost_on=date(2026, 3, 8), reason="gone"
        )
    fob = register_access_item(db, actor=actor, site_id=ids["site_id"], kind="fob", label="Fob 9")
    issue_access_item(
        db, actor=actor, item_id=int(fob["id"]), member_id=ids["members"][1], issued_on=DAY
    )
    lost = report_access_lost(
        db, actor=actor, item_id=int(fob["id"]), lost_on=date(2026, 3, 4), reason="dropped"
    )
    assert lost["state"] == "lost"
