"""Export -> import into a fresh database -> export: equality.

The importable entities (customers, components, suppliers) must come
back identical except for ``created_at``, which the target database
stamps itself. Ids coincide because the target is fresh and rows
import in export order.
"""

from __future__ import annotations

import json

from standfast.catalogue import create_customer, set_customer_status
from standfast.components import create_component, set_component_status
from standfast.data_export import export_csv, export_json, render_json
from standfast.data_import import import_rows
from standfast.import_fields import parse_import_text
from standfast.store import Database
from standfast.suppliers import create_supplier, set_supplier_status


def _seed(db: Database, actor: str) -> None:
    acme = create_customer(
        db,
        actor=actor,
        name="=Acme, Builders",
        contact_name="Jo",
        email="ops@acme.example",
        address="1 High St\nTown",
        credit_limit_cents=12345,
        payment_terms_days=14,
    )
    beta = create_customer(db, actor=actor, name="Beta Ltd")
    set_customer_status(db, actor=actor, customer_id=beta["id"], status="on_hold")
    assert acme["id"] == 1
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Steel tube",
        category="tube",
        description="@yard stock",
        stock_total=100,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
        weight_grams=4200,
        reorder_point=20,
    )
    retired = create_component(
        db, actor=actor, sku="OLD-1", name="Old fitting", category="fitting", stock_total=3
    )
    set_component_status(db, actor=actor, sku=retired["sku"], status="retired")
    supplier = create_supplier(
        db, actor=actor, name="TubeCo", email="sales@tubeco.example", payment_terms_days=45
    )
    create_supplier(db, actor=actor, name="BoardCo")
    set_supplier_status(db, actor=actor, supplier_id=supplier["id"], status="inactive")


def _without_created_at(rows: list[dict]) -> list[dict]:
    return [{key: value for key, value in row.items() if key != "created_at"} for row in rows]


def test_json_round_trip_into_fresh_database(db, actor, tmp_path) -> None:
    _seed(db, actor)
    # Damaged/lost pools travel too: set them directly as a return would.
    with db.transaction() as conn:
        conn.execute(
            "UPDATE components SET stock_damaged = 4, stock_lost = 2 WHERE sku = 'TUBE-48'"
        )
    envelope = export_json(db, actor=actor)
    target = Database(tmp_path / "fresh.db")
    target.initialise()
    for entity in ("customers", "components", "suppliers"):
        rows = parse_import_text(entity, render_json(envelope), format="json")
        report = import_rows(target, actor=actor, entity=entity, rows=rows)
        assert report["exit_code"] == 0, report["errors"]
        assert report["created"] == envelope["counts"][entity]
    reexported = export_json(target, actor=actor)
    for entity in ("customers", "components", "suppliers"):
        assert _without_created_at(reexported["entities"][entity]) == _without_created_at(
            envelope["entities"][entity]
        ), entity
    assert json.loads(render_json(reexported))["counts"] == envelope["counts"]


def test_csv_round_trip_into_fresh_database(db, actor, tmp_path) -> None:
    _seed(db, actor)
    target = Database(tmp_path / "fresh.db")
    target.initialise()
    for entity in ("customers", "components", "suppliers"):
        exported = export_csv(db, actor=actor, entity=entity)
        rows = parse_import_text(entity, exported["content"], format="csv")
        report = import_rows(target, actor=actor, entity=entity, rows=rows)
        assert report["exit_code"] == 0, report["errors"]
    original = export_json(db, actor=actor)
    reexported = export_json(target, actor=actor)
    for entity in ("customers", "components", "suppliers"):
        assert _without_created_at(reexported["entities"][entity]) == _without_created_at(
            original["entities"][entity]
        ), entity
    # The formula-looking name survived the guard and its removal.
    assert reexported["entities"]["customers"][0]["name"] == "=Acme, Builders"
