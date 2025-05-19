"""Scorecard arithmetic and preferred ranking."""

from __future__ import annotations

from datetime import date

from tests.test_subcontractor_depth import seed

from standfast.store import Database
from standfast.subcontractor_depth import raise_defect
from standfast.subcontractor_invoices import match_invoice, receive_invoice
from standfast.subcontractor_scorecard import preferred_suppliers, subcontractor_scorecard
from standfast.subcontractor_work import complete_work_order, issue_work_order
from standfast.subcontractors import create_subcontractor


def _completed(
    db: Database, actor: str, sub_id: int, hire_id: int, scheduled: date, completed: date
) -> int:
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="erect",
        agreed_price_cents=100_000,
        scheduled_date=scheduled,
        hire_id=hire_id,
    )
    complete_work_order(db, actor="pat", work_order_id=int(order["id"]), completed_on=completed)
    return int(order["id"])


def test_scorecard_exact_legs(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    first = _completed(db, actor, sub_id, hire_id, date(2026, 12, 1), date(2026, 12, 1))
    second = _completed(db, actor, sub_id, hire_id, date(2026, 12, 3), date(2026, 12, 5))
    raise_defect(
        db,
        actor=actor,
        work_order_id=second,
        severity="major",
        description="missing ties",
        raised_on=date(2026, 12, 5),
    )
    for order_id, amount in ((first, 105_000), (second, 100_000)):
        invoice = receive_invoice(
            db,
            actor=actor,
            work_order_id=order_id,
            their_reference=f"INV-{order_id}",
            amount_cents=amount,
            received_on=date(2026, 12, 6),
            due_on=date(2026, 12, 20),
        )
        match_invoice(db, actor=actor, invoice_id=int(invoice["id"]), tolerance_cents=10_000)
    card = subcontractor_scorecard(db, sub_id)
    assert card["completed_orders"] == 2
    assert card["on_time_bp"] == 5000
    assert card["late_days_total"] == 2
    assert card["avg_days_late_x100"] == 200
    assert card["defects_by_severity"] == {"minor": 0, "major": 1, "critical": 0}
    assert card["abs_variance_cents"] == 5_000
    assert card["variance_bp"] == 250
    # 400*1/2 + (300-40) + 300*(1-5000/200000) = 200 + 260 + 292
    assert card["score_legs"] == {"on_time": 200, "defects": 260, "invoice_accuracy": 292}
    assert card["score"] == 752
    assert card["score_missing"] == []


def test_unscored_firm_is_not_zero(db: Database, actor: str) -> None:
    sub_id, _hire_id = seed(db, actor)
    card = subcontractor_scorecard(db, sub_id)
    assert card["score"] is None
    assert card["on_time_bp"] is None
    assert card["score_missing"] == ["on_time", "defects", "invoice_accuracy"]
    ranking = preferred_suppliers(db)
    assert ranking["ranked"] == []
    assert [row["subcontractor_id"] for row in ranking["unscored"]] == [sub_id]


def test_ranking_orders_by_score(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    other = create_subcontractor(
        db,
        actor=actor,
        name="Beta Scaffolds",
        trade="erect",
        insurance_expires_on=date(2027, 12, 31),
    )
    for firm in (sub_id, int(other["id"])):
        order_id = _completed(db, actor, firm, hire_id, date(2026, 12, 1), date(2026, 12, 1))
        invoice = receive_invoice(
            db,
            actor=actor,
            work_order_id=order_id,
            their_reference=f"INV-{firm}",
            amount_cents=100_000,
            received_on=date(2026, 12, 6),
            due_on=date(2026, 12, 20),
        )
        match_invoice(db, actor=actor, invoice_id=int(invoice["id"]))
    # Beta picks up an open critical defect: 1000 vs 900.
    beta_order = _completed(
        db, actor, int(other["id"]), hire_id, date(2026, 12, 2), date(2026, 12, 2)
    )
    raise_defect(
        db,
        actor=actor,
        work_order_id=beta_order,
        severity="critical",
        description="unsecured board",
        raised_on=date(2026, 12, 2),
    )
    ranking = preferred_suppliers(db, trade="erect")
    assert [row["name"] for row in ranking["ranked"]] == ["Acme Scaffolds", "Beta Scaffolds"]
    assert [row["rank"] for row in ranking["ranked"]] == [1, 2]
    assert ranking["ranked"][0]["score"] == 1000
    assert ranking["ranked"][1]["score"] == 900
