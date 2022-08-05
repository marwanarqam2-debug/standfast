from __future__ import annotations

import pytest

from standfast.analytics.core import audit_trail
from standfast.catalogue import create_customer, list_customers
from standfast.components import get_component
from standfast.data_import import import_file, import_rows
from standfast.errors import NotFoundError, ValidationError
from standfast.import_fields import parse_import_text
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


def test_import_duplicate_refuse_skip_update(db, actor) -> None:
    create_customer(db, actor=actor, name="Acme", email="old@acme.example")
    rows = _rows("customers", "name,email\nacme,new@acme.example\n")
    refused = import_rows(db, actor=actor, entity="customers", rows=rows)
    assert refused["failed"] == 1
    assert refused["errors"][0]["code"] == "import_duplicate"
    assert list_customers(db)[0]["email"] == "old@acme.example"
    skipped = import_rows(db, actor=actor, entity="customers", rows=rows, on_duplicate="skip")
    assert skipped["skipped"] == 1
    assert skipped["exit_code"] == 0
    assert list_customers(db)[0]["email"] == "old@acme.example"
    updated = import_rows(db, actor=actor, entity="customers", rows=rows, on_duplicate="update")
    assert updated["updated"] == 1
    assert list_customers(db)[0]["email"] == "new@acme.example"
    assert list_customers(db)[0]["name"] == "Acme"  # identity itself is not renamed


def test_import_duplicate_within_file_and_component_update(db, actor) -> None:
    rows = _rows(
        "components",
        "sku,name,category,stock_total,weekly_hire_rate_cents\n"
        "TUBE-48,Tube,tube,100,85\n"
        "tube-48,Tube,tube,120,90\n",
    )
    report = import_rows(db, actor=actor, entity="components", rows=rows, on_duplicate="update")
    assert (report["created"], report["updated"]) == (1, 1)
    component = get_component(db, "TUBE-48")
    assert component["stock_total"] == 120
    assert component["weekly_hire_rate_cents"] == 90
    refused = import_rows(db, actor=actor, entity="components", rows=rows)
    assert refused["failed"] == 2


def test_import_supplier_update_and_status(db, actor) -> None:
    import_rows(db, actor=actor, entity="suppliers", rows=_rows("suppliers", "name\nTubeCo\n"))
    report = import_rows(
        db,
        actor=actor,
        entity="suppliers",
        rows=_rows("suppliers", "name,payment_terms_days,status\nTubeCo,45,inactive\n"),
        on_duplicate="update",
    )
    assert report["updated"] == 1
    supplier = list_suppliers(db)[0]
    assert supplier["payment_terms_days"] == 45
    assert supplier["status"] == "inactive"


def test_import_ambiguous_customer_identity(db, actor) -> None:
    create_customer(db, actor=actor, name="Acme")
    create_customer(db, actor=actor, name="Acme")
    report = import_rows(
        db,
        actor=actor,
        entity="customers",
        rows=_rows("customers", "name\nAcme\n"),
        on_duplicate="skip",
    )
    assert report["failed"] == 1
    assert report["errors"][0]["code"] == "import_identity_ambiguous"


def test_import_unexpected_error_rolls_back_whole_file(db, actor, monkeypatch) -> None:
    import standfast.data_import as data_import

    real_create = data_import.create_customer
    calls = {"n": 0}

    def exploding(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated crash")
        return real_create(*args, **kwargs)

    monkeypatch.setattr(data_import, "create_customer", exploding)
    with pytest.raises(RuntimeError):
        import_rows(
            db,
            actor=actor,
            entity="customers",
            rows=_rows("customers", "name\nAcme\nBeta\n"),
        )
    assert list_customers(db) == []
