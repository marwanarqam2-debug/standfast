"""Commercial documents: tender bid summary, budget variance."""

from __future__ import annotations

import json
from datetime import date

from standfast.budgets import create_budget, spread_annual_line
from standfast.catalogue import create_customer
from standfast.documents.commercial import budget_variance_document, tender_bid_document
from standfast.documents.core import render_document
from standfast.store import Database
from standfast.tenders import create_tender, install_default_checklist, score_checklist_item


def test_tender_bid_document(db: Database, actor: str) -> None:
    customer_id = int(create_customer(db, actor=actor, name="Acme <Builders>")["id"])
    tender = create_tender(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Tower A",
        deadline_date=date(2026, 5, 1),
        estimated_value_cents=1_000_000,
        win_probability_bp=4000,
    )
    install_default_checklist(db, actor=actor, tender_id=tender["id"])
    score_checklist_item(
        db, actor=actor, tender_id=tender["id"], criterion="expected margin", score=5
    )
    document = tender_bid_document(db, tender["id"], issued_on=date(2026, 4, 20))
    assert document["kind"] == "tender_bid"
    text = render_document(document, format="text")
    assert "TEN-000001" in text
    assert "expected margin" in text
    assert "unscored" in text
    assert "checklist incomplete" in text
    html = render_document(document, format="html")
    assert "Acme &lt;Builders&gt;" in html


def test_budget_variance_document(db: Database, actor: str) -> None:
    budget = create_budget(db, actor=actor, name="FY27", start_month="2026-04", months=2)
    spread_annual_line(
        db, actor=actor, budget_id=budget["id"], category="hire_revenue", total_cents=200_000
    )
    spread_annual_line(
        db, actor=actor, budget_id=budget["id"], category="other_cost", total_cents=10_000
    )
    document = budget_variance_document(db, budget["id"], issued_on=date(2026, 4, 15))
    assert document["kind"] == "budget_variance"
    text = render_document(document, format="text")
    assert "hire_revenue" in text
    assert "not measured" in text
    assert "Rolling forecast" in text


def test_cli_commercial_documents(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    code, out, _ = cli(
        "tender",
        "create",
        "--customer-id",
        "1",
        "--title",
        "Tower A",
        "--deadline",
        "2026-05-01",
        as_json=True,
    )
    assert code == 0
    tender_id = str(json.loads(out)["id"])
    code, out, _ = cli("document", "tender-bid", tender_id, "--date", "2026-04-20")
    assert code == 0 and "Tender Bid Summary" in out
    code, out, _ = cli(
        "budget", "create", "--name", "FY27", "--start-month", "2026-04", as_json=True
    )
    assert code == 0
    budget_id = str(json.loads(out)["id"])
    code, out, _ = cli("document", "budget-variance", budget_id, as_json=True)
    assert code == 0
    assert json.loads(out)["kind"] == "budget_variance"
