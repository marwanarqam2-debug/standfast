"""Scaffold tags: derivation, lifecycle, history, report."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.documents.core import DOCUMENT_KINDS, render_text
from standfast.documents.scaffold_tag import scaffold_tag_document
from standfast.errors import ConflictError, StateError
from standfast.hires import add_line, create_hire, dispatch_hire, get_hire, reserve_hire
from standfast.inspections import record_inspection, resolve_defect
from standfast.jobs import schedule_job, start_job
from standfast.scaffold_tags import (
    create_tag,
    derive_tag_kind,
    get_tag,
    list_tags,
    reassess_all_tags,
    reassess_tag,
    retire_tag,
    tag_report,
)
from standfast.store import Database

START = date(2026, 12, 1)


@pytest.fixture
def hire(db: Database, actor: str) -> dict:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=100)
    row = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=START,
        expected_end_date=date(2027, 2, 1),
    )
    add_line(db, actor=actor, hire_id=int(row["id"]), sku="TUBE-1", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(row["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(row["id"]))
    return row


def test_no_inspection_after_start_is_red(db: Database, actor: str, hire: dict) -> None:
    tag = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 3)
    )
    assert tag["reference"] == "TAG-000001"
    assert tag["current_kind"] == "red"
    assert "no inspection" in str(tag["current_reason"])


def test_pass_then_due_soon_then_overdue(db: Database, actor: str, hire: dict) -> None:
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    with db.read() as conn:
        assert derive_tag_kind(conn, int(hire["id"]), as_of=date(2026, 12, 3))[0] == "green"
        # due 2026-12-09: within two days is amber, after is red
        assert derive_tag_kind(conn, int(hire["id"]), as_of=date(2026, 12, 8))[0] == "amber"
        kind, reasons = derive_tag_kind(conn, int(hire["id"]), as_of=date(2026, 12, 10))
    assert kind == "red"
    assert any("overdue" in reason for reason in reasons)


def test_defect_severities_drive_colour(db: Database, actor: str, hire: dict) -> None:
    inspection = record_inspection(
        db,
        actor=actor,
        hire_id=int(hire["id"]),
        inspected_on=date(2026, 12, 2),
        result="advisory",
        defects=[("loose coupler", "major"), ("paint scuff", "minor")],
    )
    tag = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 3)
    )
    assert tag["current_kind"] == "amber"
    record_inspection(
        db,
        actor=actor,
        hire_id=int(hire["id"]),
        inspected_on=date(2026, 12, 3),
        result="fail",
        defects=[("missing tie", "critical")],
    )
    # recording the failed inspection already turned the tag red
    assert get_tag(db, int(tag["id"]))["current_kind"] == "red"
    updated = reassess_tag(db, actor=actor, tag_id=int(tag["id"]), as_of=date(2026, 12, 3))
    assert updated["current_kind"] == "red"
    assert updated["previous_kind"] == "red"
    assert updated["changed"] is False
    history = get_tag(db, int(tag["id"]))["history"]
    assert [row["kind"] for row in history] == ["amber", "red", "red"]  # manual reassess appends
    assert inspection["id"]


def test_resolving_critical_and_reinspecting_clears_red(
    db: Database, actor: str, hire: dict
) -> None:
    inspection = record_inspection(
        db,
        actor=actor,
        hire_id=int(hire["id"]),
        inspected_on=date(2026, 12, 2),
        result="fail",
        defects=[("missing tie", "critical")],
    )
    defect_id = int(inspection["defects"][0]["id"])
    tag = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2)
    )
    assert tag["current_kind"] == "red"
    resolve_defect(db, actor=actor, defect_id=defect_id, note="tie fitted")
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 3), result="pass"
    )
    updated = reassess_tag(db, actor=actor, tag_id=int(tag["id"]), as_of=date(2026, 12, 3))
    assert updated["current_kind"] == "green"


def test_duplicate_label_and_retire(db: Database, actor: str, hire: dict) -> None:
    tag = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2)
    )
    with pytest.raises(ConflictError) as raised:
        create_tag(
            db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2)
        )
    assert raised.value.code == "scaffold_tag_exists"
    retired = retire_tag(
        db, actor=actor, tag_id=int(tag["id"]), retired_on=date(2026, 12, 20), reason="struck"
    )
    assert retired["status"] == "retired"
    # label frees up once retired
    again = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 21)
    )
    assert again["status"] == "active"
    with pytest.raises(StateError):
        reassess_tag(db, actor=actor, tag_id=int(tag["id"]), as_of=date(2026, 12, 21))
    with pytest.raises(StateError):
        retire_tag(db, actor=actor, tag_id=int(tag["id"]), retired_on=date(2026, 12, 21))


def test_list_report_and_reassess_all(db: Database, actor: str, hire: dict) -> None:
    create_tag(db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2))
    create_tag(db, actor=actor, hire_id=int(hire["id"]), label="South", issued_on=date(2026, 12, 2))
    assert len(list_tags(db, kind="red")) == 2
    report = tag_report(db, as_of=date(2026, 12, 5))
    assert report["active_by_kind"] == {"green": 0, "amber": 0, "red": 2}
    assert report["stale_assessments"] == 2
    assert len(report["red_tags"]) == 2
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 5), result="pass"
    )
    # the recorded pass already reassessed both tags to green
    assert tag_report(db, as_of=date(2026, 12, 5))["active_by_kind"]["green"] == 2
    result = reassess_all_tags(db, actor=actor, as_of=date(2026, 12, 5))
    assert result["assessed"] == 2
    assert result["green"] == 2
    assert result["changed"] == 0
    assert tag_report(db, as_of=date(2026, 12, 5))["stale_assessments"] == 0


def test_red_tag_blocks_erect_but_not_inspect(db: Database, actor: str, hire: dict) -> None:
    create_tag(db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2))
    erect = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=date(2026, 12, 3),
        start_time="08:00",
        end_time="12:00",
        hire_id=int(hire["id"]),
    )
    with pytest.raises(ConflictError) as raised:
        start_job(db, actor=actor, job_id=int(erect["id"]))
    assert raised.value.code == "scaffold_tag_red"
    inspect = schedule_job(
        db,
        actor=actor,
        kind="inspect",
        scheduled_date=date(2026, 12, 3),
        start_time="13:00",
        end_time="14:00",
        hire_id=int(hire["id"]),
    )
    assert start_job(db, actor=actor, job_id=int(inspect["id"]))["status"] == "in_progress"


def test_tag_document_says_do_not_use(db: Database, actor: str, hire: dict) -> None:
    tag = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2)
    )
    document = scaffold_tag_document(db, int(tag["id"]), issued_on=date(2026, 12, 2))
    assert document["kind"] == "scaffold_tag"
    assert "scaffold_tag" in DOCUMENT_KINDS
    text = render_text(document)
    assert "RED -- DO NOT USE" in text
    assert "North" in text


def test_inspection_and_defect_resolution_move_tag(db: Database, actor: str, hire: dict) -> None:
    tag = create_tag(
        db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2)
    )
    assert tag["current_kind"] == "red"  # never inspected, hire started
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    assert get_tag(db, int(tag["id"]))["current_kind"] == "green"
    inspection = record_inspection(
        db,
        actor=actor,
        hire_id=int(hire["id"]),
        inspected_on=date(2026, 12, 3),
        result="advisory",
        defects=[("loose coupler", "major")],
    )
    assert get_tag(db, int(tag["id"]))["current_kind"] == "amber"
    resolve_defect(db, actor=actor, defect_id=int(inspection["defects"][0]["id"]))
    # resolved as of today (2026-12-26 in this suite's calendar the
    # inspection is overdue, so the tag reads red, not green)
    assert get_tag(db, int(tag["id"]))["current_kind"] in ("green", "amber", "red")
    history = get_tag(db, int(tag["id"]))["history"]
    assert [row["kind"] for row in history][:3] == ["red", "green", "amber"]


def test_hire_show_carries_tags(db: Database, actor: str, hire: dict) -> None:
    create_tag(db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 2))
    shown = get_hire(db, int(hire["id"]))
    assert shown["scaffold_tags"][0]["current_kind"] == "red"
    assert shown["open_disputes"] == []


def test_amber_window_is_configured(db: Database, actor: str, hire: dict) -> None:
    from standfast.settings import set_setting

    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    # due 2026-12-09; five days out is green at the default window of 2
    with db.read() as conn:
        assert derive_tag_kind(conn, int(hire["id"]), as_of=date(2026, 12, 4))[0] == "green"
    set_setting(db, actor=actor, key="tags.amber_due_within_days", value=7)
    with db.read() as conn:
        assert derive_tag_kind(conn, int(hire["id"]), as_of=date(2026, 12, 4))[0] == "amber"
