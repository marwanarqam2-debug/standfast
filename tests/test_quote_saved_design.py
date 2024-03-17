"""Quote from a saved design of any kind, linked design->quote->hire."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_quote_design import stock_catalogue

from standfast.catalogue import create_customer
from standfast.designs import design_traceability, revise_design, save_design
from standfast.errors import ConflictError
from standfast.quote_conversion import convert_quote
from standfast.quote_design import create_quote_from_saved_design
from standfast.quote_lifecycle import accept_quote, send_quote
from standfast.store import Database


def test_quote_from_saved_birdcage_links_and_converts(db: Database, actor: str) -> None:
    stock_catalogue(db, actor)
    customer = int(create_customer(db, actor=actor, name="Acme")["id"])
    design = save_design(
        db,
        actor=actor,
        name="Atrium",
        kind="birdcage",
        spec={"length_m": "6", "width_m": "4", "height_m": "6"},
        customer_id=customer,
    )
    quote = create_quote_from_saved_design(
        db,
        actor=actor,
        design_id=design["id"],
        customer_id=customer,
        valid_until=date(2026, 2, 1),
        hire_start_date=date(2026, 2, 2),
        hire_end_date=date(2026, 2, 16),
    )
    assert quote["design_id"] == design["id"]
    assert quote["lines"]
    send_quote(db, actor=actor, quote_id=quote["id"], sent_on=date(2026, 1, 20))
    accept_quote(db, actor=actor, quote_id=quote["id"], accepted_on=date(2026, 1, 21))
    hire = convert_quote(db, actor=actor, quote_id=quote["id"], converted_on=date(2026, 1, 22))
    assert hire["design_id"] == design["id"]
    trace = design_traceability(db, design["id"])
    assert [row["id"] for row in trace["quotes"]] == [quote["id"]]
    assert [row["id"] for row in trace["hires"]] == [hire["id"]]


def test_superseded_design_cannot_be_quoted(db: Database, actor: str) -> None:
    stock_catalogue(db, actor)
    customer = int(create_customer(db, actor=actor, name="Acme")["id"])
    design = save_design(db, actor=actor, name="Tower", kind="stair_tower", spec={"height_m": "6"})
    revise_design(db, actor=actor, design_id=design["id"], spec={"height_m": "8"})
    with pytest.raises(ConflictError) as excinfo:
        create_quote_from_saved_design(
            db,
            actor=actor,
            design_id=design["id"],
            customer_id=customer,
            valid_until=date(2026, 2, 1),
            hire_start_date=date(2026, 2, 2),
            hire_end_date=date(2026, 2, 16),
        )
    assert excinfo.value.code == "design_superseded"


def test_quote_from_saved_temporary_roof(db: Database, actor: str) -> None:
    stock_catalogue(db, actor)
    customer = int(create_customer(db, actor=actor, name="Acme")["id"])
    design = save_design(
        db,
        actor=actor,
        name="Barn roof",
        kind="temporary_roof",
        spec={"span_m": "10", "length_m": "20"},
        customer_id=customer,
    )
    quote = create_quote_from_saved_design(
        db,
        actor=actor,
        design_id=design["id"],
        customer_id=customer,
        valid_until=date(2026, 2, 1),
        hire_start_date=date(2026, 2, 2),
        hire_end_date=date(2026, 2, 16),
    )
    skus = {line["sku"] for line in quote["lines"]}
    assert {"TUBE-ROOF-BEAM", "TUBE-RAFTER", "TUBE-PURLIN", "SHEET-ROOF"} <= skus


def test_quote_from_saved_propping(db: Database, actor: str) -> None:
    stock_catalogue(db, actor)
    customer = int(create_customer(db, actor=actor, name="Acme")["id"])
    design = save_design(
        db,
        actor=actor,
        name="Slab props",
        kind="propping",
        spec={
            "length_m": "10",
            "width_m": "6",
            "height_m": "3",
            "imposed_load_kg_per_m2": "500",
        },
        customer_id=customer,
    )
    quote = create_quote_from_saved_design(
        db,
        actor=actor,
        design_id=design["id"],
        customer_id=customer,
        valid_until=date(2026, 2, 1),
        hire_start_date=date(2026, 2, 2),
        hire_end_date=date(2026, 2, 16),
    )
    quantities = {line["sku"]: line["quantity"] for line in quote["lines"]}
    assert quantities["PROP-ADJUSTABLE"] == 35
    assert quantities["HEAD-PLATE"] == 35
