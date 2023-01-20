from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.contracts import create_contract, set_rebate_tier
from standfast.documents.builders import framework_contract_document
from standfast.documents.core import render_document
from standfast.store import Database


def test_framework_contract_document(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme <Scaffolds>")
    contract = create_contract(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        title="Framework",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
        committed_min_spend_cents=100_000,
    )
    set_rebate_tier(
        db,
        actor=actor,
        contract_id=int(contract["id"]),
        threshold_cents=50_000,
        rebate_basis_points=250,
    )
    document = framework_contract_document(db, int(contract["id"]), issued_on=date(2026, 6, 1))
    text = render_document(document, format="text")
    assert "Framework Contract Summary" in text
    assert "2.50%" in text
    html = render_document(document, format="html")
    assert "Acme &lt;Scaffolds&gt;" in html
