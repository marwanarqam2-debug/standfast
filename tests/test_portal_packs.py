"""Customer portal packs: definitions, generation, manifest."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.portal_packs import (
    archive_pack,
    create_pack,
    due_packs,
    generate_pack,
    get_pack,
    list_packs,
    manifest_hash,
    next_due,
    parse_sections,
    pause_pack,
    period_start,
    resume_pack,
)
from standfast.store import Database


def test_parse_sections() -> None:
    assert parse_sections("hires, invoices") == ["hires", "invoices"]
    with pytest.raises(ValidationError) as raised:
        parse_sections("hires,secrets")
    assert raised.value.code == "portal_section_unknown"
    with pytest.raises(ValidationError):
        parse_sections("hires,hires")
    with pytest.raises(ValidationError):
        parse_sections("  ")


def test_cadence_arithmetic() -> None:
    assert next_due("weekly", date(2026, 12, 25)) == date(2027, 1, 1)
    assert next_due("monthly", date(2026, 1, 31)) == date(2026, 2, 28)
    assert next_due("quarterly", date(2026, 11, 30)) == date(2027, 2, 28)
    assert period_start("weekly", date(2026, 12, 25)) == date(2026, 12, 19)
    assert period_start("monthly", date(2026, 12, 25)) == date(2026, 11, 26)


def test_manifest_hash_stable_and_sensitive() -> None:
    sections = [{"name": "hires", "rows": [["HIRE-1"]]}]
    assert manifest_hash(sections) == manifest_hash(list(sections))
    assert len(manifest_hash(sections)) == 64
    changed = [{"name": "hires", "rows": [["HIRE-2"]]}]
    assert manifest_hash(changed) != manifest_hash(sections)


@pytest.fixture
def customer(db: Database, actor: str) -> dict:
    row = create_customer(db, actor=actor, name="Acme Builders")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=100)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(row["id"]),
        start_date=date(2026, 12, 1),
        expected_end_date=date(2027, 2, 1),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    return row


def test_create_generate_and_log(db: Database, actor: str, customer: dict) -> None:
    pack = create_pack(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        name="Monthly summary",
        sections="hires,balance,requests",
        cadence="monthly",
        first_due_on=date(2026, 12, 25),
    )
    assert pack["reference"] == "PPACK-000001"
    with pytest.raises(ConflictError):
        create_pack(
            db,
            actor=actor,
            customer_id=int(customer["id"]),
            name="Monthly summary",
            sections="hires",
            cadence="weekly",
            first_due_on=date(2026, 12, 25),
        )
    assert [row["id"] for row in due_packs(db, as_of=date(2026, 12, 25))] == [pack["id"]]
    assert due_packs(db, as_of=date(2026, 12, 24)) == []
    generated = generate_pack(
        db, actor=actor, pack_id=int(pack["id"]), generated_on=date(2026, 12, 25)
    )
    assert generated["sent"] is False
    assert generated["section_counts"] == {"hires": 1, "balance": 1, "requests": 0}
    assert generated["next_due_on"] == "2027-01-25"
    assert len(generated["manifest_sha256"]) == 64
    document = generated["document"]
    assert document["kind"] == "portal_pack"
    assert any("does not send" in note for note in document["notes"])
    shown = get_pack(db, int(pack["id"]))
    assert shown["section_list"] == ["hires", "balance", "requests"]
    assert len(shown["generations"]) == 1
    assert shown["generations"][0]["manifest_sha256"] == generated["manifest_sha256"]
    assert due_packs(db, as_of=date(2026, 12, 26)) == []


def test_late_generation_keeps_schedule(db: Database, actor: str, customer: dict) -> None:
    pack = create_pack(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        name="Weekly",
        sections="hires",
        cadence="weekly",
        first_due_on=date(2026, 12, 4),
    )
    generated = generate_pack(
        db, actor=actor, pack_id=int(pack["id"]), generated_on=date(2026, 12, 25)
    )
    # Due dates advance from the schedule (4, 11, 18, 25 Dec), so the
    # next due is 1 Jan, not a week after whenever it was remembered.
    assert generated["next_due_on"] == "2027-01-01"


def test_pause_resume_archive(db: Database, actor: str, customer: dict) -> None:
    pack = create_pack(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        name="Pack",
        sections="balance",
        cadence="quarterly",
        first_due_on=date(2026, 12, 25),
    )
    pack_id = int(pack["id"])
    assert pause_pack(db, actor=actor, pack_id=pack_id)["status"] == "paused"
    with pytest.raises(StateError):
        generate_pack(db, actor=actor, pack_id=pack_id, generated_on=date(2026, 12, 25))
    assert resume_pack(db, actor=actor, pack_id=pack_id)["status"] == "active"
    assert archive_pack(db, actor=actor, pack_id=pack_id)["status"] == "archived"
    with pytest.raises(StateError):
        pause_pack(db, actor=actor, pack_id=pack_id)
    assert [row["id"] for row in list_packs(db, status="archived")] == [pack_id]
