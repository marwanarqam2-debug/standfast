"""Work-order and cross-hire documents: text, HTML escaping, numbering."""

from __future__ import annotations

import sys
from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.cross_hire import create_cross_hire, receive_cross_hire
from standfast.documents.core import render_document, save_document
from standfast.documents.operations import (
    cross_hire_note_document,
    subcontractor_work_order_document,
)
from standfast.hires import create_hire
from standfast.store import Database
from standfast.subcontractor_work import issue_work_order
from standfast.subcontractors import create_subcontractor


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_work_order_document(db: Database, actor: str, tmp_path) -> None:  # type: ignore[no-untyped-def]
    customer = create_customer(db, actor=actor, name="Acme Builders")
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 16),
    )
    firm = create_subcontractor(
        db,
        actor=actor,
        name="Erect <b>Co</b>",
        trade="erect",
        insurance_expires_on=date(2027, 1, 1),
    )
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=int(firm["id"]),
        hire_id=int(hire["id"]),
        description="Erect north elevation",
        agreed_price_cents=125000,
        scheduled_date=date(2026, 2, 3),
    )
    document = subcontractor_work_order_document(db, int(order["id"]))
    text = render_document(document)
    assert "Subcontractor Work Order SWO-000001" in text
    assert "Agreed price:" in text and "1250.00" in text
    html = render_document(document, format="html")
    assert "Erect &lt;b&gt;Co&lt;/b&gt;" in html
    saved = save_document(
        db,
        actor=actor,
        document=document,
        output=str(tmp_path / "wo.txt"),
        format="text",
    )
    assert str(saved["number"]).startswith("WOR-")


def test_cross_hire_note_document(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=5,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    order = create_cross_hire(
        db,
        actor=actor,
        supplier_name="Rival Scaffolds",
        sku="TUBE-48",
        quantity=10,
        weekly_rate_cents=600,
        period_from=date(2026, 2, 2),
        period_to=date(2026, 2, 16),
    )
    receive_cross_hire(
        db,
        actor=actor,
        order_id=int(order["id"]),
        quantity=10,
        received_on=date(2026, 2, 2),
    )
    document = cross_hire_note_document(db, int(order["id"]), issued_on=date(2026, 2, 20))
    text = render_document(document)
    assert "Cross-Hire Note XHO-000001" in text
    assert "Overdue by 4 day(s)" in text
    assert "Period cost:" in text
