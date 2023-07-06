"""Site operations edge cases: not-found, states, mismatches."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_site_ops import DAY, seed

from standfast.catalogue import create_site
from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.site_access import (
    get_access_item,
    issue_access_item,
    register_access_item,
    report_access_lost,
    return_access_item,
)
from standfast.site_ops import (
    get_induction,
    induction_expiry_report,
    record_induction,
    revoke_induction,
)
from standfast.site_snags import (
    get_snag,
    list_snags,
    raise_snag,
    record_weather_delay,
    start_snag,
    weather_delay_report,
)
from standfast.site_talks import (
    add_diary_entry,
    get_toolbox_talk,
    list_diary_entries,
    record_toolbox_talk,
)
from standfast.store import Database


def test_induction_edges(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    with pytest.raises(NotFoundError):
        record_induction(
            db,
            actor=actor,
            site_id=999,
            member_id=ids["members"][0],
            inducted_on=DAY,
            expires_on=date(2026, 12, 31),
            inducted_by="Mgr",
        )
    with pytest.raises(NotFoundError):
        get_induction(db, 999)
    induction = record_induction(
        db,
        actor=actor,
        site_id=ids["site_id"],
        member_id=ids["members"][0],
        inducted_on=date(2026, 3, 10),
        expires_on=date(2026, 12, 31),
        inducted_by="Mgr",
    )
    assert get_induction(db, int(induction["id"]), as_of=DAY)["state"] == "not_yet_valid"
    with pytest.raises(ValidationError):
        revoke_induction(
            db, actor=actor, induction_id=int(induction["id"]), revoked_on=DAY, reason="x"
        )
    revoke_induction(
        db,
        actor=actor,
        induction_id=int(induction["id"]),
        revoked_on=date(2026, 3, 11),
        reason="left",
    )
    with pytest.raises(StateError):
        revoke_induction(
            db,
            actor=actor,
            induction_id=int(induction["id"]),
            revoked_on=date(2026, 3, 12),
            reason="again",
        )
    with pytest.raises(ValidationError):
        induction_expiry_report(db, as_of=DAY, within_days=-1)


def test_access_edges(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    with pytest.raises(NotFoundError):
        get_access_item(db, 999)
    item = register_access_item(db, actor=actor, site_id=ids["site_id"], kind="key", label="Gate")
    with pytest.raises(StateError):
        return_access_item(db, actor=actor, item_id=int(item["id"]), returned_on=DAY)
    issue_access_item(
        db, actor=actor, item_id=int(item["id"]), member_id=ids["members"][0], issued_on=DAY
    )
    with pytest.raises(ValidationError):
        return_access_item(db, actor=actor, item_id=int(item["id"]), returned_on=date(2026, 3, 1))
    report_access_lost(db, actor=actor, item_id=int(item["id"]), lost_on=DAY, reason="gone")
    with pytest.raises(StateError):
        report_access_lost(db, actor=actor, item_id=int(item["id"]), lost_on=DAY, reason="again")
    with pytest.raises(StateError):
        issue_access_item(
            db,
            actor=actor,
            item_id=int(item["id"]),
            member_id=ids["members"][0],
            issued_on=DAY,
        )


def test_talk_and_diary_edges(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    with pytest.raises(ValidationError):
        record_toolbox_talk(
            db,
            actor=actor,
            held_on=DAY,
            topic="Heights",
            presenter="Jo",
            attendee_member_ids=[ids["members"][0]] * 2,
        )
    with pytest.raises(NotFoundError):
        record_toolbox_talk(
            db,
            actor=actor,
            held_on=DAY,
            topic="Heights",
            presenter="Jo",
            attendee_member_ids=ids["members"],
            job_id=999,
        )
    with pytest.raises(NotFoundError):
        get_toolbox_talk(db, 999)
    other = create_site(db, actor=actor, customer_id=ids["customer_id"], name="Other")
    with pytest.raises(ValidationError):
        add_diary_entry(
            db,
            actor=actor,
            site_id=int(other["id"]),
            entry_date=DAY,
            entry="wrong site",
            hire_id=ids["hire_id"],
        )
    with pytest.raises(NotFoundError):
        add_diary_entry(
            db,
            actor=actor,
            site_id=ids["site_id"],
            entry_date=DAY,
            entry="no hire",
            hire_id=999,
        )
    with pytest.raises(ValidationError):
        list_diary_entries(db, category="gossip")


def test_weather_and_snag_edges(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    with pytest.raises(NotFoundError):
        record_weather_delay(
            db, actor=actor, job_id=999, delay_date=DAY, condition="rain", lost_minutes=60
        )
    with pytest.raises(ValidationError):
        weather_delay_report(db, date_from=date(2026, 3, 2), date_to=date(2026, 3, 1))
    with pytest.raises(NotFoundError):
        raise_snag(db, actor=actor, hire_id=999, title="x", raised_on=DAY)
    with pytest.raises(ValidationError):
        raise_snag(
            db,
            actor=actor,
            hire_id=ids["hire_id"],
            title="x",
            raised_on=DAY,
            due_on=date(2026, 3, 1),
        )
    with pytest.raises(NotFoundError):
        get_snag(db, 999)
    with pytest.raises(ValidationError):
        list_snags(db, status="done")
    snag = raise_snag(db, actor=actor, hire_id=ids["hire_id"], title="Gap", raised_on=DAY)
    with pytest.raises(ValidationError):
        start_snag(db, actor=actor, snag_id=int(snag["id"]), on_date=date(2026, 3, 1))
