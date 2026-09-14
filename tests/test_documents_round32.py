"""Round 32 documents: lifecycle and contract profitability."""

from __future__ import annotations

from datetime import date

from tests.test_contract_profitability import _seed

from standfast.catalogue import create_component
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.governance import (
    contract_profitability_document,
    lifecycle_document,
)
from standfast.lifecycle import record_lifecycle_event, set_expected_life
from standfast.store import Database


def test_document_kinds_round32() -> None:
    assert len(DOCUMENT_KINDS) == 40
    assert "lifecycle" in DOCUMENT_KINDS
    assert "contract_profitability" in DOCUMENT_KINDS


def test_lifecycle_document(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=10,
        replacement_cost_cents=1_200,
    )
    record_lifecycle_event(
        db,
        actor=actor,
        sku="TUBE-48",
        kind="acquired",
        quantity=10,
        occurred_on=date(2016, 1, 1),
        unit_cost_cents=900,
        supplier_name="SteelCo",
    )
    set_expected_life(db, actor=actor, sku="TUBE-48", years=10)
    document = lifecycle_document(db, 1, issued_on=date(2026, 6, 1))
    assert document["kind"] == "lifecycle"
    text = render_document(document, format="text")
    assert "TUBE-48" in text
    assert "acquired" in text


def test_contract_profitability_document(db: Database) -> None:
    _seed(db)
    document = contract_profitability_document(db, 1, issued_on=date(2026, 6, 1))
    assert document["kind"] == "contract_profitability"
    text = render_document(document, format="text")
    assert "FC-000001" in text
    assert "renegotiate" in text
    assert "frozen accruals" in text
