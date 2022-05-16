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


def test_update_supplier_fields(db: Database, actor: str) -> None:
    from standfast.suppliers import update_supplier

    supplier = create_supplier(db, actor=actor, name="TubeCo", email="a@tubeco.example")
    updated = update_supplier(
        db, actor=actor, supplier_id=int(supplier["id"]), phone="01234", email=""
    )
    assert updated["phone"] == "01234"
    assert updated["email"] is None  # empty string clears
    assert updated["name"] == "TubeCo"
    with pytest.raises(ValidationError) as exc:
        update_supplier(db, actor=actor, supplier_id=int(supplier["id"]))
    assert exc.value.code == "supplier_update_empty"
    with pytest.raises(ValidationError):
        update_supplier(db, actor=actor, supplier_id=int(supplier["id"]), email="bad")


def test_update_supplier_name_clash(db: Database, actor: str) -> None:
    from standfast.suppliers import update_supplier

    create_supplier(db, actor=actor, name="TubeCo")
    other = create_supplier(db, actor=actor, name="BoardCo")
    with pytest.raises(ConflictError) as exc:
        update_supplier(db, actor=actor, supplier_id=int(other["id"]), name="TubeCo")
    assert exc.value.code == "supplier_exists"
    renamed = update_supplier(db, actor=actor, supplier_id=int(other["id"]), name="BoardCo Ltd")
    assert renamed["name"] == "BoardCo Ltd"


def test_supplier_status_round_trip(db: Database, actor: str) -> None:
    from standfast.suppliers import set_supplier_status

    supplier = create_supplier(db, actor=actor, name="TubeCo")
    inactive = set_supplier_status(
        db, actor=actor, supplier_id=int(supplier["id"]), status="inactive"
    )
    assert inactive["status"] == "inactive"
    assert [row["name"] for row in list_suppliers(db, status="inactive")] == ["TubeCo"]
    active = set_supplier_status(db, actor=actor, supplier_id=int(supplier["id"]), status="active")
    assert active["status"] == "active"
    with pytest.raises(ValidationError):
        set_supplier_status(db, actor=actor, supplier_id=int(supplier["id"]), status="closed")


def _priced(db: Database, actor: str) -> tuple[int, int]:
    from standfast.suppliers import set_supplier_price

    create_component(db, actor=actor, sku="TUBE-48", name="Tube", category="tube")
    create_component(db, actor=actor, sku="BOARD-225", name="Board", category="board")
    tube_co = create_supplier(db, actor=actor, name="TubeCo")
    board_co = create_supplier(db, actor=actor, name="BoardCo")
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(tube_co["id"]),
        sku="TUBE-48",
        unit_price_cents=1800,
        lead_days=5,
        minimum_order_quantity=10,
        supplier_sku="TC-48",
    )
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=int(board_co["id"]),
        sku="TUBE-48",
        unit_price_cents=1750,
        lead_days=9,
    )
    return int(tube_co["id"]), int(board_co["id"])


def test_price_list_set_show_and_cheapest_first(db: Database, actor: str) -> None:
    from standfast.suppliers import list_supplier_prices

    tube_co, _ = _priced(db, actor)
    shown = get_supplier(db, tube_co)
    assert len(shown["prices"]) == 1
    price = shown["prices"][0]
    assert price["sku"] == "TUBE-48"
    assert price["unit_price_cents"] == 1800
    assert price["lead_days"] == 5
    assert price["minimum_order_quantity"] == 10
    assert price["supplier_sku"] == "TC-48"
    rows = list_supplier_prices(db, sku="TUBE-48")
    assert [row["supplier_name"] for row in rows] == ["BoardCo", "TubeCo"]
    assert list_suppliers(db)[1]["priced_components"] == 1


def test_repricing_updates_in_place(db: Database, actor: str) -> None:
    from standfast.suppliers import list_supplier_prices, set_supplier_price

    tube_co, _ = _priced(db, actor)
    set_supplier_price(
        db,
        actor=actor,
        supplier_id=tube_co,
        sku="TUBE-48",
        unit_price_cents=1650,
        lead_days=3,
    )
    rows = list_supplier_prices(db, supplier_id=tube_co)
    assert len(rows) == 1
    assert rows[0]["unit_price_cents"] == 1650
    assert rows[0]["lead_days"] == 3
    assert rows[0]["minimum_order_quantity"] == 1


def test_remove_price_withdraws_and_reprice_reactivates(db: Database, actor: str) -> None:
    from standfast.suppliers import (
        list_supplier_prices,
        remove_supplier_price,
        set_supplier_price,
    )

    tube_co, _ = _priced(db, actor)
    removed = remove_supplier_price(db, actor=actor, supplier_id=tube_co, sku="TUBE-48")
    assert removed["status"] == "inactive"
    assert list_supplier_prices(db, supplier_id=tube_co) == []
    assert len(list_supplier_prices(db, supplier_id=tube_co, include_inactive=True)) == 1
    with pytest.raises(NotFoundError) as exc:
        remove_supplier_price(db, actor=actor, supplier_id=tube_co, sku="TUBE-48")
    assert exc.value.code == "supplier_price_not_found"
    set_supplier_price(db, actor=actor, supplier_id=tube_co, sku="TUBE-48", unit_price_cents=1700)
    assert len(list_supplier_prices(db, supplier_id=tube_co)) == 1


def test_price_validation(db: Database, actor: str) -> None:
    from standfast.suppliers import set_supplier_price, set_supplier_status

    tube_co, _ = _priced(db, actor)
    with pytest.raises(NotFoundError):
        set_supplier_price(db, actor=actor, supplier_id=tube_co, sku="NOPE-1", unit_price_cents=1)
    with pytest.raises(ValidationError):
        set_supplier_price(db, actor=actor, supplier_id=tube_co, sku="TUBE-48", unit_price_cents=-1)
    with pytest.raises(ValidationError):
        set_supplier_price(
            db,
            actor=actor,
            supplier_id=tube_co,
            sku="TUBE-48",
            unit_price_cents=1,
            minimum_order_quantity=0,
        )
    with pytest.raises(ValidationError):
        set_supplier_price(
            db,
            actor=actor,
            supplier_id=tube_co,
            sku="TUBE-48",
            unit_price_cents=1,
            lead_days=-1,
        )
    set_supplier_status(db, actor=actor, supplier_id=tube_co, status="inactive")
    with pytest.raises(ConflictError) as exc:
        set_supplier_price(db, actor=actor, supplier_id=tube_co, sku="TUBE-48", unit_price_cents=1)
    assert exc.value.code == "supplier_inactive"


def test_update_supplier_all_fields_and_price_unknowns(db: Database, actor: str) -> None:
    from standfast.suppliers import (
        list_supplier_prices,
        remove_supplier_price,
        update_supplier,
    )

    supplier = create_supplier(db, actor=actor, name="TubeCo")
    updated = update_supplier(
        db,
        actor=actor,
        supplier_id=int(supplier["id"]),
        contact_name="Jo",
        address="1 Yard Way",
        payment_terms_days=14,
        notes="delivers Tuesdays",
    )
    assert updated["contact_name"] == "Jo"
    assert updated["address"] == "1 Yard Way"
    assert updated["payment_terms_days"] == 14
    assert updated["notes"] == "delivers Tuesdays"
    with pytest.raises(NotFoundError):
        remove_supplier_price(db, actor=actor, supplier_id=int(supplier["id"]), sku="NOPE-1")
    with pytest.raises(NotFoundError):
        list_supplier_prices(db, sku="NOPE-1")
    with pytest.raises(NotFoundError):
        list_supplier_prices(db, supplier_id=99)
