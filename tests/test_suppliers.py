"""Suppliers: creation, listing and the price list attached to a show."""

from __future__ import annotations

import pytest

from standfast.catalogue import create_component
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database
from standfast.suppliers import create_supplier, get_supplier, list_suppliers


def test_create_and_show_supplier(db: Database, actor: str) -> None:
    supplier = create_supplier(
        db,
        actor=actor,
        name="TubeCo Ltd",
        contact_name="Jo Mercer",
        email="sales@tubeco.example",
        phone="01234 567890",
        payment_terms_days=45,
    )
    assert supplier["name"] == "TubeCo Ltd"
    assert supplier["status"] == "active"
    assert supplier["payment_terms_days"] == 45
    shown = get_supplier(db, int(supplier["id"]))
    assert shown["prices"] == []


def test_supplier_name_is_unique_and_email_checked(db: Database, actor: str) -> None:
    create_supplier(db, actor=actor, name="TubeCo")
    with pytest.raises(ConflictError) as exc:
        create_supplier(db, actor=actor, name="TubeCo")
    assert exc.value.code == "supplier_exists"
    with pytest.raises(ValidationError) as exc:
        create_supplier(db, actor=actor, name="BoardCo", email="not-an-email")
    assert exc.value.code == "email_invalid"
    with pytest.raises(ValidationError):
        create_supplier(db, actor=actor, name="  ")
    with pytest.raises(ValidationError):
        create_supplier(db, actor=actor, name="BoardCo", payment_terms_days=366)


def test_list_suppliers_counts_priced_components(db: Database, actor: str) -> None:
    create_supplier(db, actor=actor, name="TubeCo")
    create_supplier(db, actor=actor, name="BoardCo")
    rows = list_suppliers(db)
    assert [row["name"] for row in rows] == ["BoardCo", "TubeCo"]
    assert all(row["priced_components"] == 0 for row in rows)
    assert list_suppliers(db, status="inactive") == []
    with pytest.raises(ValidationError):
        list_suppliers(db, status="closed")


def test_get_unknown_supplier(db: Database) -> None:
    with pytest.raises(NotFoundError) as exc:
        get_supplier(db, 99)
    assert exc.value.code == "supplier_not_found"
    assert exc.value.exit_code == 1


def test_supplier_creation_is_audited(db: Database, actor: str) -> None:
    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube")
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    with db.read() as conn:
        rows = conn.execute(
            "SELECT action, actor FROM audit_log WHERE entity_type = 'supplier'"
        ).fetchall()
    assert [(row[0], row[1]) for row in rows] == [("supplier.create", actor)]
    assert supplier["id"] == 1
