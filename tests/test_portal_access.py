"""Portal access grants: window, sections, revocation, log."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.portal_access import (
    check_access,
    create_grant,
    get_grant,
    grant_state,
    list_grants,
    revoke_grant,
)
from standfast.portal_access_reports import access_log, access_summary, expiring_grants
from standfast.portal_packs import create_pack, generate_pack
from standfast.store import Database

JAN = date(2027, 1, 1)
MAR = date(2027, 3, 31)


@pytest.fixture
def customer(db: Database, actor: str) -> dict:
    return create_customer(db, actor=actor, name="Acme Builders")


def _grant(db: Database, actor: str, customer_id: int, **overrides: object) -> dict:
    fields: dict[str, object] = {
        "customer_id": customer_id,
        "contact_name": "Jo Site",
        "contact_email": "jo@acme.example",
        "sections": "hires,invoices",
        "valid_from": JAN,
        "valid_to": MAR,
    }
    fields.update(overrides)
    return create_grant(db, actor=actor, **fields)  # type: ignore[arg-type]


def test_grant_window_states_are_derived(db: Database, actor: str, customer: dict) -> None:
    grant = _grant(db, actor, customer["id"])
    assert grant["reference"].startswith("PGRANT-")
    assert grant_state(grant, date(2026, 12, 31)) == "pending"
    assert grant_state(grant, JAN) == "active"
    assert grant_state(grant, MAR) == "active"
    assert grant_state(grant, date(2027, 4, 1)) == "expired"
    listed = list_grants(db, as_of=date(2027, 2, 1), state="active")
    assert [row["id"] for row in listed] == [grant["id"]]
    assert list_grants(db, as_of=date(2027, 5, 1), state="active") == []


def test_grant_validation_and_overlap(db: Database, actor: str, customer: dict) -> None:
    with pytest.raises(ValidationError):
        _grant(db, actor, customer["id"], valid_from=MAR, valid_to=JAN)
    with pytest.raises(ValidationError):
        _grant(db, actor, customer["id"], sections="hires,secrets")
    with pytest.raises(ValidationError):
        _grant(db, actor, customer["id"], contact_email="not-an-email")
    _grant(db, actor, customer["id"])
    with pytest.raises(ConflictError) as raised:
        _grant(db, actor, customer["id"], valid_from=date(2027, 3, 1), valid_to=date(2027, 6, 30))
    assert raised.value.code == "portal_grant_overlap"
    # A window starting the day after the first ends does not overlap.
    later = _grant(
        db, actor, customer["id"], valid_from=date(2027, 4, 1), valid_to=date(2027, 6, 30)
    )
    assert later["state"] == "active"


def test_check_access_logs_allowed_and_denied(db: Database, actor: str, customer: dict) -> None:
    grant = _grant(db, actor, customer["id"])
    allowed = check_access(
        db, actor=actor, grant_id=grant["id"], sections="hires", as_of=date(2027, 2, 1)
    )
    assert allowed["allowed"] is True and allowed["record_only"] is True
    denied = check_access(
        db, actor=actor, grant_id=grant["id"], sections="hires,balance", as_of=date(2027, 2, 1)
    )
    assert denied["allowed"] is False
    assert "balance" in denied["reason"]
    assert denied["permitted_sections"] == ["hires"]
    expired = check_access(
        db, actor=actor, grant_id=grant["id"], sections="hires", as_of=date(2027, 4, 1)
    )
    assert expired["allowed"] is False and "expired" in expired["reason"]
    other = create_customer(db, actor=actor, name="Other Ltd")
    wrong = check_access(
        db,
        actor=actor,
        grant_id=grant["id"],
        sections="hires",
        as_of=date(2027, 2, 1),
        customer_id=other["id"],
    )
    assert wrong["allowed"] is False and "another customer" in wrong["reason"]
    log = access_log(db, grant_id=grant["id"])
    assert [row["outcome"] for row in log] == ["denied", "denied", "denied", "allowed"]
    assert len(access_log(db, outcome="denied")) == 3
    with pytest.raises(ValidationError):
        access_log(db, outcome="maybe")


def test_revoke_and_expiring_and_summary(db: Database, actor: str, customer: dict) -> None:
    grant = _grant(db, actor, customer["id"])
    unused = _grant(db, actor, customer["id"], contact_email="kim@acme.example", contact_name="Kim")
    expiring = expiring_grants(db, as_of=date(2027, 3, 15), within_days=30)
    assert {row["id"] for row in expiring} == {grant["id"], unused["id"]}
    assert expiring[0]["days_remaining"] == 16
    with pytest.raises(ValidationError):
        expiring_grants(db, as_of=JAN, within_days=-1)
    revoked = revoke_grant(
        db, actor=actor, grant_id=grant["id"], reason="left the firm", revoked_on=date(2027, 2, 1)
    )
    assert revoked["state"] == "revoked"
    with pytest.raises(StateError):
        revoke_grant(
            db, actor=actor, grant_id=grant["id"], reason="again", revoked_on=date(2027, 2, 2)
        )
    check_access(db, actor=actor, grant_id=grant["id"], sections="hires", as_of=date(2027, 2, 3))
    summary = access_summary(db, as_of=date(2027, 2, 3))
    assert summary["grant_count"] == 2
    assert summary["revoked_grants"] == 1 and summary["active_grants"] == 1
    assert summary["denied"] == 1 and summary["unused_grants"] == 1
    shown = get_grant(db, grant["id"], as_of=date(2027, 2, 3))
    assert len(shown["access_log"]) == 1


def test_pack_generation_honours_grant(db: Database, actor: str, customer: dict) -> None:
    pack = create_pack(
        db,
        actor=actor,
        customer_id=customer["id"],
        name="Monthly",
        sections="hires,invoices,balance",
        cadence="monthly",
        first_due_on=date(2027, 1, 31),
    )
    grant = _grant(db, actor, customer["id"])
    result = generate_pack(
        db, actor=actor, pack_id=pack["id"], generated_on=date(2027, 1, 31), grant_id=grant["id"]
    )
    assert result["effective_sections"] == ["hires", "invoices"]
    assert result["withheld_sections"] == ["balance"]
    assert set(result["section_counts"]) == {"hires", "invoices"}
    log = access_log(db, grant_id=grant["id"])
    assert log[0]["action"] == "generate" and log[0]["outcome"] == "allowed"
    assert log[0]["generation_id"] == result["generation_id"]


def test_pack_generation_denied_grant_logs_and_refuses(
    db: Database, actor: str, customer: dict
) -> None:
    pack = create_pack(
        db,
        actor=actor,
        customer_id=customer["id"],
        name="Monthly",
        sections="balance",
        cadence="monthly",
        first_due_on=date(2027, 1, 31),
    )
    grant = _grant(db, actor, customer["id"])
    with pytest.raises(ValidationError) as raised:
        generate_pack(
            db,
            actor=actor,
            pack_id=pack["id"],
            generated_on=date(2027, 1, 31),
            grant_id=grant["id"],
        )
    assert raised.value.code == "portal_grant_denied"
    log = access_log(db, grant_id=grant["id"])
    assert len(log) == 1 and log[0]["outcome"] == "denied"
    assert "does not cover" in log[0]["detail"]
    # The pack was not advanced by the refused generation.
    from standfast.portal_packs import get_pack

    assert get_pack(db, pack["id"])["generations"] == []
    expired = _grant(
        db,
        actor,
        customer["id"],
        contact_email="old@acme.example",
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    with pytest.raises(ValidationError):
        generate_pack(
            db,
            actor=actor,
            pack_id=pack["id"],
            generated_on=date(2027, 1, 31),
            grant_id=expired["id"],
        )
    assert access_log(db, grant_id=expired["id"])[0]["outcome"] == "denied"
