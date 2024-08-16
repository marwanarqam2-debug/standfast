from __future__ import annotations
import sys

import csv
import io
import json
import stat
from datetime import date

import pytest

from standfast.analytics.core import audit_trail
from standfast.catalogue import create_component, create_customer, create_site
from standfast.data_export import (
    EXPORT_ENTITIES,
    TOP_LEVEL_ENTITIES,
    export_columns,
    export_csv,
    export_entity_catalogue,
    export_json,
    guard_formula_cell,
    render_csv,
    render_json,
    write_export_file,
)
from standfast.errors import ConflictError, ValidationError
from standfast.hires import add_line, create_hire
from standfast.store import Database
from standfast.suppliers import create_supplier
from standfast.workforce import create_crew, create_vehicle


def _seed(db: Database, actor: str) -> None:
    customer = create_customer(
        db, actor=actor, name="Acme Builders", email="ops@acme.example", credit_limit_cents=500_00
    )
    site = create_site(db, actor=actor, customer_id=customer["id"], name="Depot")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Steel tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer["id"],
        site_id=site["id"],
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 12),
    )
    add_line(db, actor=actor, hire_id=hire["id"], sku="TUBE-48", quantity=40)
    create_crew(db, actor=actor, name="Alpha", members=[("Jo Mercer", "supervisor")])
    create_vehicle(db, actor=actor, registration="AB12 CDE", capacity_kg=3500)
    create_supplier(db, actor=actor, name="TubeCo", email="sales@tubeco.example")


def test_export_json_envelope_counts_and_nesting(db, actor) -> None:
    _seed(db, actor)
    envelope = export_json(db, actor=actor)
    assert envelope["format"] == "standfast-export"
    assert envelope["format_version"] == 1
    assert envelope["schema_version"] >= 8
    assert envelope["exported_at"]
    assert set(envelope["counts"]) == set(EXPORT_ENTITIES)
    assert envelope["counts"]["customers"] == 1
    assert envelope["counts"]["hire_lines"] == 1
    assert envelope["counts"]["invoices"] == 0
    assert set(envelope["entities"]) == set(TOP_LEVEL_ENTITIES)
    hire = envelope["entities"]["hires"][0]
    assert hire["lines"][0]["sku"] == "TUBE-48"
    assert hire["lines"][0]["quantity"] == 40
    crew = envelope["entities"]["crews"][0]
    assert crew["members"][0]["name"] == "Jo Mercer"
    assert envelope["entities"]["customers"][0]["credit_limit_cents"] == 500_00


def test_export_json_is_deterministic_and_exhaustive(db, actor) -> None:
    for index in range(30):
        create_customer(db, actor=actor, name=f"Customer {index:02d}")
    first = export_json(db, actor=actor)
    second = export_json(db, actor=actor)
    assert first["counts"]["customers"] == 30
    assert [row["id"] for row in first["entities"]["customers"]] == list(range(1, 31))
    assert first["entities"] == second["entities"]
    assert json.loads(render_json(first))["counts"] == first["counts"]


def test_export_requires_actor_and_is_audited(db, actor) -> None:
    create_customer(db, actor=actor, name="Acme")
    with pytest.raises(ValidationError) as raised:
        export_json(db, actor=" ")
    assert raised.value.code == "actor_required"
    export_json(db, actor=actor)
    entries = audit_trail(db, entity_type="export")
    assert entries[0]["action"] == "data.export_json"
    assert entries[0]["actor"] == actor


def test_export_columns_unknown_entity_refused() -> None:
    with pytest.raises(ValidationError) as raised:
        export_columns("audit_log")
    assert raised.value.code == "export_entity_unknown"
    assert raised.value.exit_code == 2


def test_export_csv_stable_columns_quoting_and_none(db, actor) -> None:
    create_customer(db, actor=actor, name='Acme, "Builders"\nLtd', address="1 High St, Town")
    create_customer(db, actor=actor, name="Beta")
    result = export_csv(db, actor=actor, entity="customers")
    assert result["row_count"] == 2
    lines = result["content"].splitlines()
    assert lines[0] == ",".join(export_columns("customers"))
    rows = list(csv.DictReader(io.StringIO(result["content"])))
    assert rows[0]["name"] == 'Acme, "Builders"\nLtd'
    assert rows[0]["email"] == ""
    assert rows[1]["name"] == "Beta"
    entries = audit_trail(db, entity_type="export")
    assert entries[0]["action"] == "data.export_csv"


def test_csv_formula_injection_guard() -> None:
    for payload in ("=2+5", "+2+5", "-2+5", "@SUM(A1:A9)", "  =cmd", "\t@cmd"):
        assert guard_formula_cell(payload) == "'" + payload
    assert guard_formula_cell("Acme") == "Acme"
    assert guard_formula_cell(-500) == -500
    assert guard_formula_cell(None) is None
    rendered = render_csv(
        "customers",
        [
            {
                "id": 1,
                "name": "=HYPERLINK(evil)",
                "contact_name": None,
                "email": None,
                "phone": None,
                "address": "@home",
                "credit_limit_cents": -1,
                "status": "active",
                "payment_terms_days": 30,
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ],
    )
    assert "'=HYPERLINK(evil)" in rendered
    assert "'@home" in rendered
    assert ",-1," in rendered


def test_export_csv_unknown_entity_and_actor(db, actor) -> None:
    with pytest.raises(ValidationError) as raised:
        export_csv(db, actor=actor, entity="secrets")
    assert raised.value.code == "export_entity_unknown"
    with pytest.raises(ValidationError):
        export_csv(db, actor="", entity="customers")


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_write_export_file_atomic_0600_and_no_overwrite(tmp_path) -> None:
    target = tmp_path / "exports" / "customers.csv"
    result = write_export_file(target, "id,name\n1,Acme\n")
    assert target.read_text() == "id,name\n1,Acme\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert result["bytes"] == len(b"id,name\n1,Acme\n")
    assert len(result["sha256"]) == 64
    with pytest.raises(ConflictError) as raised:
        write_export_file(target, "other")
    assert raised.value.code == "export_file_exists"
    assert raised.value.exit_code == 1
    assert target.read_text() == "id,name\n1,Acme\n"
    write_export_file(target, "id,name\n2,Beta\n", overwrite=True)
    assert "Beta" in target.read_text()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert not list(target.parent.glob(".standfast-export-*"))


def test_export_entity_catalogue() -> None:
    catalogue = export_entity_catalogue()
    by_entity = {entry["entity"]: entry for entry in catalogue}
    assert by_entity["customers"]["importable"] is True
    assert by_entity["hires"]["importable"] is False
    assert by_entity["hire_lines"]["top_level"] is False
    assert by_entity["customers"]["columns"][0] == "id"


def test_export_labour_and_transfer_entities(db: Database) -> None:
    from datetime import date

    from standfast.timesheets import add_entry, create_timesheet
    from standfast.workforce import add_crew_member, create_crew

    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2400
    )
    sheet = create_timesheet(
        db,
        actor="sam",
        member_id=int(crew["members"][0]["id"]),
        week_start=date(2026, 12, 21),
    )
    add_entry(
        db,
        actor="sam",
        timesheet_id=int(sheet["id"]),
        entry_date=date(2026, 12, 21),
        minutes=480,
    )
    envelope = export_json(db, actor="sam")
    entities = envelope["entities"]
    assert entities["crews"][0]["members"][0]["hourly_rate_cents"] == 2400
    assert entities["timesheets"][0]["entries"][0]["minutes"] == 480
    assert entities["timesheets"][0]["entries"][0]["cost_cents"] == 19200
    for entity in (
        "leave_records",
        "availability_exceptions",
        "yards",
        "yard_locations",
        "component_locations",
        "transfer_orders",
    ):
        assert entity in entities, entity
    assert envelope["counts"]["timesheet_entries"] == 1
