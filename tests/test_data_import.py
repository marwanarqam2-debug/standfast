from __future__ import annotations

import pytest

from standfast.catalogue import create_customer, list_customers
from standfast.components import get_component
from standfast.data_import import import_file, import_rows
from standfast.errors import NotFoundError, ValidationError
from standfast.import_fields import parse_import_text
from standfast.reports import audit_trail
from standfast.suppliers import list_suppliers


def _rows(entity: str, text: str):
    return parse_import_text(entity, text, format="csv")


def test_import_customers_creates_through_domain_with_audit(db, actor) -> None:
    report = import_rows(
        db,
        actor=actor,
        entity="customers",
        rows=_rows(
            "customers",
            "name,email,credit_limit_cents,payment_terms_days,status\n"
            "Acme,ops@acme.example,50000,14,active\n"
            "Beta,,,30,on_hold\n",
        ),
        source_name="customers.csv",
    )
    assert report["exit_code"] == 0
    assert report["created"] == 2
    customers = list_customers(db)
    assert customers[0]["credit_limit_cents"] == 50000
    assert customers[1]["status"] == "on_hold"
    actions = [entry["action"] for entry in audit_trail(db)]
    assert "customer.create" in actions
    assert "data.import" in actions


def test_import_dry_run_reports_without_writing(db, actor) -> None:
    rows = _rows("suppliers", "name,email\nTubeCo,sales@tubeco.example\nBad,not-an-email\n")
    report = import_rows(db, actor=actor, entity="suppliers", rows=rows, dry_run=True)
    assert report["dry_run"] is True
    assert report["created"] == 1
    assert report["failed"] == 1
    assert report["exit_code"] == 1
    assert report["errors"][0]["row"] == 3
    assert report["errors"][0]["code"] == "email_invalid"
    assert list_suppliers(db) == []
    assert audit_trail(db, entity_type="import") == []


def test_import_partial_success_commits_good_rows(db, actor) -> None:
    report = import_rows(
        db,
        actor=actor,
        entity="components",
        rows=_rows(
            "components",
            "sku,name,category,stock_total,stock_damaged\n"
            "TUBE-48,Tube,tube,100,5\n"
            "BOARD-225,Board,board,10,20\n"
            "COUPLER, Coupler ,fitting,50,0\n",
        ),
    )
    assert report["created"] == 2
    assert report["failed"] == 1
    assert report["exit_code"] == 1
    assert report["errors"][0]["row"] == 3
    assert report["errors"][0]["code"] == "stock_below_commitments"
    assert get_component(db, "TUBE-48")["stock_damaged"] == 5
    assert get_component(db, "COUPLER")["stock_total"] == 50


def test_import_missing_required_and_unknown_field_rows(db, actor) -> None:
    report = import_rows(
        db,
        actor=actor,
        entity="components",
        rows=[
            (1, {"sku": "TUBE-48"}),
            (2, {"sku": "X-1", "name": "X", "category": "tube", "zz": 1}),
        ],
    )
    assert report["failed"] == 2
    codes = [error["code"] for error in report["errors"]]
    assert codes.count("import_field_missing") == 2
    assert "import_unknown_field" in codes


def test_import_file_format_inference_and_errors(db, actor, tmp_path) -> None:
    path = tmp_path / "customers.json"
    path.write_text('[{"name": "Acme"}]')
    report = import_file(db, actor=actor, entity="customers", path=path)
    assert report["created"] == 1
    assert report["source"] == "customers.json"
    with pytest.raises(NotFoundError) as raised:
        import_file(db, actor=actor, entity="customers", path=tmp_path / "nope.csv")
    assert raised.value.code == "import_file_not_found"
    odd = tmp_path / "customers.txt"
    odd.write_text("name\nBeta\n")
    with pytest.raises(ValidationError) as raised:
        import_file(db, actor=actor, entity="customers", path=odd)
    assert raised.value.code == "import_format_unknown"
    report = import_file(db, actor=actor, entity="customers", path=odd, format="csv")
    assert report["created"] == 1


def test_import_actor_and_mode_validated(db, actor) -> None:
    with pytest.raises(ValidationError):
        import_rows(db, actor="", entity="customers", rows=[])
    with pytest.raises(ValidationError) as raised:
        import_rows(db, actor=actor, entity="customers", rows=[], on_duplicate="merge")
    assert raised.value.code == "import_duplicate_mode_invalid"
    create_customer(db, actor=actor, name="Acme")
    report = import_rows(db, actor=actor, entity="customers", rows=[], dry_run=True)
    assert report["total_rows"] == 0
    assert report["exit_code"] == 0
