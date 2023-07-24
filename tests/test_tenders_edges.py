"""Tender edge paths: missing records, closed customer, marginal score."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.budget_reports import actuals_by_category_month
from standfast.catalogue import create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.job_costing import set_cost_estimate
from standfast.store import Database
from standfast.tender_reports import deadline_report
from standfast.tenders import (
    add_checklist_item,
    create_tender,
    decide_tender,
    get_tender,
    list_tenders,
    score_checklist_item,
    submit_tender,
    withdraw_tender,
)


def test_create_tender_missing_and_closed_customer(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        create_tender(db, actor=actor, customer_id=999, title="X", deadline_date=date(2026, 5, 1))
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    with pytest.raises(NotFoundError):
        create_tender(
            db,
            actor=actor,
            customer_id=customer_id,
            title="X",
            deadline_date=date(2026, 5, 1),
            site_id=999,
        )
    with db.transaction() as conn:
        conn.execute("UPDATE customers SET status = 'closed' WHERE id = ?", (customer_id,))
    with pytest.raises(ConflictError):
        create_tender(
            db, actor=actor, customer_id=customer_id, title="X", deadline_date=date(2026, 5, 1)
        )


def test_list_filters_and_marginal_assessment(db: Database, actor: str) -> None:
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    tender = create_tender(
        db, actor=actor, customer_id=customer_id, title="X", deadline_date=date(2026, 5, 1)
    )
    assert [t["id"] for t in list_tenders(db, status="draft", customer_id=customer_id)] == [
        tender["id"]
    ]
    assert list_tenders(db, status="won") == []
    add_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="margin", weight=10)
    score_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="margin", score=3)
    assessment = get_tender(db, tender["id"])["assessment"]
    assert assessment["score_bp"] == 6000
    assert assessment["recommendation"] == "marginal"
    with pytest.raises(NotFoundError):
        score_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="nope", score=1)
    with pytest.raises(ValidationError):
        add_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="x", weight=0)


def test_decided_tender_checklist_frozen_and_won_reason_refused(db: Database, actor: str) -> None:
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    tender = create_tender(
        db, actor=actor, customer_id=customer_id, title="X", deadline_date=date(2026, 5, 1)
    )
    submit_tender(db, actor=actor, tender_id=tender["id"], submitted_on=date(2026, 4, 20))
    with pytest.raises(ValidationError):
        decide_tender(
            db,
            actor=actor,
            tender_id=tender["id"],
            outcome="won",
            decided_on=date(2026, 5, 10),
            loss_reason="price",
        )
    decide_tender(
        db, actor=actor, tender_id=tender["id"], outcome="won", decided_on=date(2026, 5, 10)
    )
    with pytest.raises(StateError):
        add_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="x", weight=5)
    with pytest.raises(StateError):
        score_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="x", score=1)


def test_deadline_window_and_empty_actuals(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError):
        deadline_report(db, as_of=date(2026, 4, 1), within_days=366)
    assert actuals_by_category_month(db, []) == {}
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    tender = create_tender(
        db, actor=actor, customer_id=customer_id, title="Far", deadline_date=date(2027, 1, 1)
    )
    withdraw_tender(db, actor=actor, tender_id=tender["id"])
    report = deadline_report(db, as_of=date(2026, 4, 1), within_days=14)
    assert report["tenders"] == []


def test_cost_estimate_missing_job(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        set_cost_estimate(db, actor=actor, job_id=999, labour_cents=100)
