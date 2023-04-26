"""Toolbox talks and site diary."""

from __future__ import annotations

import pytest
from tests.test_site_ops import DAY, seed

from standfast.errors import ValidationError
from standfast.site_talks import (
    add_diary_entry,
    list_diary_entries,
    list_toolbox_talks,
    record_toolbox_talk,
)
from standfast.store import Database


def test_toolbox_and_diary(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    talk = record_toolbox_talk(
        db,
        actor=actor,
        held_on=DAY,
        topic="Working at height",
        presenter="Jo",
        attendee_member_ids=ids["members"],
        site_id=ids["site_id"],
        job_id=ids["job_id"],
    )
    assert [a["member_name"] for a in talk["attendees"]] == ["Jo", "Sam"]
    assert len(list_toolbox_talks(db, member_id=ids["members"][0])) == 1
    with pytest.raises(ValidationError):
        record_toolbox_talk(
            db,
            actor=actor,
            held_on=DAY,
            topic="Empty",
            presenter="Jo",
            attendee_member_ids=[],
        )
    entry = add_diary_entry(
        db,
        actor=actor,
        site_id=ids["site_id"],
        entry_date=DAY,
        entry="First lift complete",
        category="progress",
        hire_id=ids["hire_id"],
        job_id=ids["job_id"],
    )
    assert entry["category"] == "progress"
    assert len(list_diary_entries(db, hire_id=ids["hire_id"])) == 1
