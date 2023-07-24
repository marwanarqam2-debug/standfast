"""Budgets/tenders in export envelope and metrics snapshot."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.budgets import activate_budget, create_budget, spread_annual_line
from standfast.catalogue import create_customer
from standfast.data_export import export_json
from standfast.store import Database
from standfast.tenders import add_checklist_item, create_tender


def test_export_and_metrics_include_budgets_and_tenders(db: Database, actor: str) -> None:
    budget = create_budget(db, actor=actor, name="FY27", start_month="2026-04", months=3)
    spread_annual_line(
        db, actor=actor, budget_id=budget["id"], category="hire_revenue", total_cents=300_000
    )
    activate_budget(db, actor=actor, budget_id=budget["id"])
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    tender = create_tender(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Tower A",
        deadline_date=date(2026, 4, 10),
        estimated_value_cents=500_000,
        win_probability_bp=5000,
    )
    add_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="margin", weight=10)

    envelope = export_json(db, actor=actor)
    assert envelope["counts"]["budgets"] == 1
    assert envelope["counts"]["budget_lines"] == 3
    assert envelope["counts"]["tenders"] == 1
    assert envelope["counts"]["tender_checklist_items"] == 1
    exported_budget = envelope["entities"]["budgets"][0]
    assert len(exported_budget["lines"]) == 3
    exported_tender = envelope["entities"]["tenders"][0]
    assert exported_tender["checklist"][0]["criterion"] == "margin"

    metrics = collect_metrics(db, as_of=date(2026, 4, 15))
    assert metrics["budgets"]["by_status"] == {"draft": 0, "active": 1, "closed": 0}
    assert metrics["budgets"]["active_covering_month"] == 1
    assert metrics["budgets"]["active_revenue_budget_month_cents"] == 100_000
    assert metrics["tenders"]["by_status"]["draft"] == 1
    assert metrics["tenders"]["open_weighted_value_cents"] == 250_000
    assert metrics["tenders"]["open_overdue"] == 1
    assert metrics["tenders"]["win_rate_bp"] is None
