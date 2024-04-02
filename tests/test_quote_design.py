"""Quote from design take-off: SKU mapping and priced lines."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.design import make_spec
from standfast.quote_design import DEFAULT_SKU_MAPPING, create_quote_from_design
from standfast.store import Database

CATEGORIES = {
    "standards": "tube",
    "ledgers": "tube",
    "transoms": "tube",
    "boards": "board",
    "toe_boards": "board",
    "guardrails": "tube",
    "diagonal_bracing": "tube",
    "ties": "fitting",
    "couplers_right_angle": "coupler",
    "couplers_swivel": "coupler",
    "couplers_sleeve": "coupler",
    "base_plates": "fitting",
    "sole_boards": "board",
    "stair_treads": "fitting",
    "landing_boards": "board",
    "gates": "fitting",
    "ballast_blocks": "fitting",
    "anchors": "fitting",
    "needles": "tube",
    "ladders": "fitting",
    "roof_beams": "tube",
    "rafters": "tube",
    "purlins": "tube",
    "sheeting_sheets": "board",
    "props": "fitting",
    "head_plates": "fitting",
}


@pytest.fixture
def customer(db: Database, actor: str) -> int:
    return int(create_customer(db, actor=actor, name="Acme Builders")["id"])


def stock_catalogue(db: Database, actor: str, *, skip: str | None = None) -> None:
    for key, sku in DEFAULT_SKU_MAPPING.items():
        if key == skip:
            continue
        create_component(
            db,
            actor=actor,
            sku=sku,
            name=key.replace("_", " ").title(),
            category=CATEGORIES[key],
            stock_total=1000,
            weekly_hire_rate_cents=100,
        )


def design_quote(db: Database, actor: str, customer_id: int, **overrides: object) -> dict:
    kwargs: dict = {
        "actor": actor,
        "customer_id": customer_id,
        "spec": make_spec(facade_length_m="10", height_m="6"),
        "valid_until": date(2026, 2, 1),
        "hire_start_date": date(2026, 2, 2),
        "hire_end_date": date(2026, 2, 16),
    }
    kwargs.update(overrides)
    return create_quote_from_design(db, **kwargs)


def test_quote_from_design_prices_every_takeoff_item(
    db: Database, actor: str, customer: int
) -> None:
    stock_catalogue(db, actor)
    quote = design_quote(db, actor, customer, tax_rate_basis_points=2000)
    quantities = {line["sku"]: line["quantity"] for line in quote["lines"]}
    assert quantities == {
        "TUBE-STANDARD": 36,
        "TUBE-LEDGER": 40,
        "TUBE-TRANSOM": 18,
        "BOARD-225": 90,
        "BOARD-TOE": 21,
        "TUBE-GUARDRAIL": 42,
        "TUBE-BRACE": 12,
        "TIE-TUBE": 6,
        "COUPLER-RA": 212,
        "COUPLER-SWIVEL": 24,
        "COUPLER-SLEEVE": 24,
        "BASE-PLATE": 12,
        "SOLE-BOARD": 12,
    }
    # Every line: quantity x 2 hire weeks x 100 cents catalogue rate.
    total_units = sum(quantities.values())
    assert quote["subtotal_cents"] == total_units * 2 * 100
    assert quote["tax_cents"] == quote["subtotal_cents"] // 5
    # The design record is stored with the quote for audit.
    assert quote["design"]["geometry"]["bays"] == 5
    assert quote["design"]["inputs"]["load_class"] == "medium"
    assert "not structural certification" in quote["design"]["disclaimer"]


def test_missing_skus_all_named_and_no_quote_created(
    db: Database, actor: str, customer: int
) -> None:
    from standfast.errors import ValidationError
    from standfast.quotes import list_quotes

    stock_catalogue(db, actor, skip="boards")
    with pytest.raises(ValidationError) as raised:
        design_quote(db, actor, customer)
    assert raised.value.code == "quote_design_sku_missing"
    assert "boards -> BOARD-225" in raised.value.message
    assert list_quotes(db) == []  # rolled back, no part-priced draft


def test_sku_mapping_override(db: Database, actor: str, customer: int) -> None:
    stock_catalogue(db, actor, skip="boards")
    create_component(
        db,
        actor=actor,
        sku="BRD-38",
        name="Board 38 mm",
        category="board",
        stock_total=500,
        weekly_hire_rate_cents=90,
    )
    quote = design_quote(db, actor, customer, sku_mapping={"boards": "brd-38"})
    board_line = next(line for line in quote["lines"] if line["sku"] == "BRD-38")
    assert board_line["quantity"] == 90
    assert board_line["weekly_rate_cents"] == 90


def test_unknown_mapping_key_refused(db: Database, actor: str, customer: int) -> None:
    from standfast.errors import ValidationError

    stock_catalogue(db, actor)
    with pytest.raises(ValidationError) as raised:
        design_quote(db, actor, customer, sku_mapping={"boardz": "BOARD-225"})
    assert raised.value.code == "quote_design_mapping_unknown_item"


def test_zero_quantity_item_needs_no_sku(db: Database, actor: str, customer: int) -> None:
    # Single lift: no sleeve couplers, so their SKU may be absent.
    stock_catalogue(db, actor, skip="couplers_sleeve")
    quote = design_quote(db, actor, customer, spec=make_spec(facade_length_m="1.8", height_m="1.5"))
    skus = {line["sku"] for line in quote["lines"]}
    assert "COUPLER-SLEEVE" not in skus
    assert quote["design"]["geometry"]["lifts"] == 1


def test_retired_mapped_component_refused(db: Database, actor: str, customer: int) -> None:
    from standfast.errors import ConflictError
    from standfast.quotes import list_quotes

    stock_catalogue(db, actor)
    with db.transaction() as conn:
        conn.execute("UPDATE components SET status = 'retired' WHERE sku = 'BOARD-225'")
    with pytest.raises(ConflictError) as raised:
        design_quote(db, actor, customer)
    assert raised.value.code == "component_retired"
    assert "boards -> BOARD-225" in raised.value.message
    assert list_quotes(db) == []
