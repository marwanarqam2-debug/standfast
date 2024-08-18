"""Failure-path edges for export, import, backup and stocktake."""

from __future__ import annotations

import sys

import pytest
from tests.test_stocktake import seed_yard

import standfast.backup as backup_module
import standfast.files as files_module
import standfast.import_fields as import_fields
from standfast.backup import create_backup, verify_backup
from standfast.components import create_component
from standfast.data_export import write_export_file
from standfast.data_import import import_file, import_rows
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.import_fields import coerce_row, parse_import_text
from standfast.stocktake import create_stocktake, get_stocktake, record_count
from standfast.stocktake_approval import approve_stocktake
from standfast.stocktake_lifecycle import submit_stocktake
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard, set_yard_status


def test_backup_create_failure_leaves_no_partial_files(db, actor, tmp_path, monkeypatch) -> None:
    def explode(path, content, *, overwrite=False):
        raise OSError("disk full")

    monkeypatch.setattr(backup_module, "write_export_file", explode)
    with pytest.raises(OSError):
        create_backup(db, actor=actor, output_dir=tmp_path / "b")
    assert list((tmp_path / "b").iterdir()) == []


def test_verify_plain_text_and_wrong_format_manifest(tmp_path) -> None:
    plain = tmp_path / "plain.db"
    plain.write_text("this is not sqlite at all, just words " * 20)
    report = verify_backup(plain)
    assert report["status"] == "error"
    assert report["problems"]
    manifest = tmp_path / "plain.db.manifest.json"
    manifest.write_text('{"format": "something-else"}')
    report = verify_backup(plain)
    codes = {problem["code"] for problem in report["problems"]}
    assert "backup_manifest_invalid" in codes


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_write_export_file_failure_cleans_temporary(tmp_path, monkeypatch) -> None:
    def explode(source, target):
        raise OSError("rename failed")

    monkeypatch.setattr(files_module.os, "replace", explode)
    with pytest.raises(OSError):
        write_export_file(tmp_path / "out.csv", "id\n1\n")
    assert list(tmp_path.iterdir()) == []


def test_import_unreadable_and_bounds(db, actor, tmp_path, monkeypatch) -> None:
    directory = tmp_path / "customers.csv"
    directory.mkdir()
    with pytest.raises(ValidationError) as raised:
        import_file(db, actor=actor, entity="customers", path=directory)
    assert raised.value.code == "import_file_unreadable"
    monkeypatch.setattr(import_fields, "MAX_IMPORT_BYTES", 4)
    with pytest.raises(ValidationError) as raised:
        parse_import_text("customers", "name\nAcme\n", format="csv")
    assert raised.value.code == "import_file_too_large"
    monkeypatch.setattr(import_fields, "MAX_IMPORT_BYTES", 50_000_000)
    monkeypatch.setattr(import_fields, "MAX_IMPORT_ROWS", 1)
    with pytest.raises(ValidationError) as raised:
        parse_import_text("customers", "name\nAcme\nBeta\n", format="csv")
    assert raised.value.code == "import_too_many_rows"


def test_import_json_shape_edges() -> None:
    with pytest.raises(ValidationError) as raised:
        parse_import_text(
            "customers",
            '{"format": "other", "entities": {"customers": []}}',
            format="json",
        )
    assert raised.value.code == "import_format_unknown"
    with pytest.raises(ValidationError) as raised:
        parse_import_text(
            "customers",
            '{"format": "standfast-export", "entities": {"suppliers": []}}',
            format="json",
        )
    assert raised.value.code == "import_entity_missing"
    with pytest.raises(ValidationError) as raised:
        parse_import_text("customers", '{"customers": {"name": "Acme"}}', format="json")
    assert raised.value.code == "import_json_shape"
    with pytest.raises(ValidationError):
        parse_import_text("customers", '"just a string"', format="json")
    values, errors = coerce_row("components", {"sku": "X-1", "stock_total": [1]})
    assert errors[0]["code"] == "import_field_type"
    assert values == {"sku": "X-1"}


def test_import_component_negative_stock_and_status_update(db, actor) -> None:
    report = import_rows(
        db,
        actor=actor,
        entity="components",
        rows=[(1, {"sku": "X-1", "name": "X", "category": "tube", "stock_total": -5})],
    )
    assert report["failed"] == 1
    assert report["errors"][0]["code"] == "int_negative"
    import_rows(
        db,
        actor=actor,
        entity="components",
        rows=[(1, {"sku": "X-1", "name": "X", "category": "tube", "stock_total": 5})],
    )
    report = import_rows(
        db,
        actor=actor,
        entity="components",
        rows=[(1, {"sku": "X-1", "status": "retired"})],
        on_duplicate="update",
    )
    assert report["updated"] == 1


def test_stocktake_closed_yard_scopes(db, actor) -> None:
    yard = create_yard(db, actor=actor, name="Closing Yard")
    bay = create_location(db, actor=actor, yard_id=yard["id"], code="C1")
    set_yard_status(db, actor=actor, yard_id=yard["id"], status="closed")
    with pytest.raises(ConflictError) as raised:
        create_stocktake(db, actor=actor, location_id=bay["id"])
    assert raised.value.code == "yard_closed"
    with pytest.raises(ConflictError) as raised:
        create_stocktake(db, actor=actor, yard_id=yard["id"])
    assert raised.value.code == "yard_closed"


def test_approve_guards_against_tampered_review_state(db, actor) -> None:
    yard, a1, a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, yard_id=yard["id"])
    for sku, location, quantity in (
        ("TUBE-48", a1, 60),
        ("TUBE-48", a2, 40),
        ("BOARD-225", a1, 50),
    ):
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku=sku,
            location_id=location["id"],
            quantity=quantity,
        )
    submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    # Simulate a line losing its count after submission.
    with db.transaction() as conn:
        conn.execute(
            "UPDATE stocktake_lines SET counted_quantity = NULL, counted_by = NULL,"
            " counted_at = NULL WHERE id = (SELECT MIN(id) FROM stocktake_lines)"
        )
    with pytest.raises(StateError) as raised:
        approve_stocktake(db, actor="manager", stocktake_id=stocktake["id"])
    assert raised.value.code == "stocktake_uncounted_lines"


def test_submit_open_stocktake_with_direct_counts(db, actor) -> None:
    _yard, a1, _a2 = seed_yard(db, actor)
    stocktake = create_stocktake(db, actor=actor, location_id=a1["id"], recount_threshold_units=1)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE stocktake_lines SET counted_quantity = expected_quantity - 5,"
            " counted_by = 'jo', counted_at = '2026-01-02T00:00:00+00:00'"
            " WHERE stocktake_id = ?",
            (stocktake["id"],),
        )
    submitted = submit_stocktake(db, actor=actor, stocktake_id=stocktake["id"])
    assert submitted["status"] == "counting"
    assert submitted["pending_recounts"] == 2
    assert get_stocktake(db, stocktake["id"])["status"] == "counting"


def test_record_count_closed_location(db, actor) -> None:
    yard = create_yard(db, actor=actor, name="Yard")
    bay = create_location(db, actor=actor, yard_id=yard["id"], code="B1")
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube", stock_total=5)
    put_away(db, actor=actor, sku="TUBE-48", location_id=bay["id"], quantity=5)
    stocktake = create_stocktake(db, actor=actor, location_id=bay["id"])
    with db.transaction() as conn:
        conn.execute("UPDATE yard_locations SET status = 'closed' WHERE id = ?", (bay["id"],))
    with pytest.raises(ConflictError) as raised:
        record_count(
            db,
            actor="jo",
            stocktake_id=stocktake["id"],
            sku="TUBE-48",
            location_id=bay["id"],
            quantity=5,
        )
    assert raised.value.code == "location_closed"
