"""Tenders: lifecycle, checklist scoring, conversion, reports."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database
from standfast.tender_conversion import convert_tender_to_quote
from standfast.tender_reports import deadline_report, pipeline_report, win_loss_report
from standfast.tenders import (
    add_checklist_item,
    create_tender,
    decide_tender,
    get_tender,
    install_default_checklist,
    revise_tender_estimate,
    score_checklist_item,
    submit_tender,
    weighted_value_cents,
    withdraw_tender,
)


def _customer(db: Database, actor: str) -> int:
    return int(create_customer(db, actor=actor, name="Acme")["id"])


def _tender(db: Database, actor: str, **overrides: object) -> dict:  # type: ignore[type-arg]
    kwargs: dict[str, object] = {
        "customer_id": _customer(db, actor),
        "title": "Tower A scaffold",
        "deadline_date": date(2026, 5, 1),
        "estimated_value_cents": 1_000_000,
        "win_probability_bp": 4000,
    }
    kwargs.update(overrides)
    return create_tender(db, actor=actor, **kwargs)  # type: ignore[arg-type]


def test_weighted_value_half_up() -> None:
    assert weighted_value_cents(1_000_000, 4000) == 400_000
    assert weighted_value_cents(101, 5000) == 51  # 50.5 rounds up
    assert weighted_value_cents(100, 3333) == 33


def test_create_and_revise(db: Database, actor: str) -> None:
    tender = _tender(db, actor)
    assert tender["reference"] == "TEN-000001"
    assert tender["status"] == "draft"
    assert tender["weighted_value_cents"] == 400_000
    revised = revise_tender_estimate(
        db, actor=actor, tender_id=tender["id"], win_probability_bp=5000
    )
    assert revised["weighted_value_cents"] == 500_000
    assert revised["estimated_value_cents"] == 1_000_000
    with pytest.raises(ValidationError):
        revise_tender_estimate(db, actor=actor, tender_id=tender["id"])
    with pytest.raises(ValidationError):
        _tender(db, actor, win_probability_bp=10001)


def test_lifecycle_rules(db: Database, actor: str) -> None:
    tender = _tender(db, actor)
    with pytest.raises(StateError):
        decide_tender(
            db, actor=actor, tender_id=tender["id"], outcome="won", decided_on=date(2026, 4, 1)
        )
    with pytest.raises(ValidationError):  # after deadline
        submit_tender(db, actor=actor, tender_id=tender["id"], submitted_on=date(2026, 5, 2))
    submitted = submit_tender(
        db, actor=actor, tender_id=tender["id"], submitted_on=date(2026, 4, 20)
    )
    assert submitted["status"] == "submitted"
    with pytest.raises(ValidationError):  # lost needs a reason
        decide_tender(
            db, actor=actor, tender_id=tender["id"], outcome="lost", decided_on=date(2026, 5, 10)
        )
    with pytest.raises(ValidationError):  # decided before submitted
        decide_tender(
            db, actor=actor, tender_id=tender["id"], outcome="won", decided_on=date(2026, 4, 19)
        )
    lost = decide_tender(
        db,
        actor=actor,
        tender_id=tender["id"],
        outcome="lost",
        decided_on=date(2026, 5, 10),
        loss_reason="price",
    )
    assert lost["status"] == "lost" and lost["loss_reason"] == "price"
    with pytest.raises(StateError):  # estimate is history now
        revise_tender_estimate(db, actor=actor, tender_id=tender["id"], win_probability_bp=1)
    with pytest.raises(StateError):
        withdraw_tender(db, actor=actor, tender_id=tender["id"])


def test_checklist_scoring_and_recommendation(db: Database, actor: str) -> None:
    tender = _tender(db, actor)
    installed = install_default_checklist(db, actor=actor, tender_id=tender["id"])
    assert installed["installed"] == 6
    assert install_default_checklist(db, actor=actor, tender_id=tender["id"])["installed"] == 0
    assessment = get_tender(db, tender["id"])["assessment"]
    assert assessment["complete"] is False
    assert assessment["recommendation"] is None
    assert assessment["score_bp"] is None
    # Score everything 4/5 except margin 5/5: weighted 4.23/5 -> 8462 bp.
    for item in installed["checklist"]:
        score = 5 if item["criterion"] == "expected margin" else 4
        score_checklist_item(
            db, actor=actor, tender_id=tender["id"], criterion=item["criterion"], score=score
        )
    assessment = get_tender(db, tender["id"])["assessment"]
    # weights total 43, earned 10*5 + 33*4 = 182 of 215 -> 8465 bp
    assert assessment["score_bp"] == 8465
    assert assessment["complete"] is True
    assert assessment["recommendation"] == "bid"
    with pytest.raises(ConflictError):
        add_checklist_item(
            db, actor=actor, tender_id=tender["id"], criterion="expected margin", weight=5
        )
    with pytest.raises(ValidationError):
        score_checklist_item(
            db, actor=actor, tender_id=tender["id"], criterion="expected margin", score=6
        )


def test_no_bid_recommendation(db: Database, actor: str) -> None:
    tender = _tender(db, actor)
    add_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="margin", weight=10)
    score_checklist_item(db, actor=actor, tender_id=tender["id"], criterion="margin", score=1)
    assessment = get_tender(db, tender["id"])["assessment"]
    assert assessment["score_bp"] == 2000
    assert assessment["recommendation"] == "no_bid"


def test_convert_to_quote_once(db: Database, actor: str) -> None:
    tender = _tender(db, actor)
    result = convert_tender_to_quote(
        db,
        actor=actor,
        tender_id=tender["id"],
        valid_until=date(2026, 5, 15),
        hire_start_date=date(2026, 6, 1),
        hire_end_date=date(2026, 6, 15),
    )
    assert result["converted_quote_id"] == result["quote"]["id"]
    assert result["quote"]["customer_id"] == tender["customer_id"]
    assert "TEN-000001" in result["quote"]["notes"]
    with pytest.raises(ConflictError):
        convert_tender_to_quote(
            db,
            actor=actor,
            tender_id=tender["id"],
            valid_until=date(2026, 5, 15),
            hire_start_date=date(2026, 6, 1),
            hire_end_date=date(2026, 6, 15),
        )
    withdrawn = _tender(db, actor, title="Other")
    withdraw_tender(db, actor=actor, tender_id=withdrawn["id"])
    with pytest.raises(StateError):
        convert_tender_to_quote(
            db,
            actor=actor,
            tender_id=withdrawn["id"],
            valid_until=date(2026, 5, 15),
            hire_start_date=date(2026, 6, 1),
            hire_end_date=date(2026, 6, 15),
        )


def test_pipeline_deadline_and_win_loss(db: Database, actor: str) -> None:
    customer_id = _customer(db, actor)
    open_tender = create_tender(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Open",
        deadline_date=date(2026, 4, 10),
        estimated_value_cents=500_000,
        win_probability_bp=5000,
    )
    won = create_tender(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Won",
        deadline_date=date(2026, 3, 1),
        estimated_value_cents=800_000,
        win_probability_bp=6000,
    )
    lost = create_tender(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Lost",
        deadline_date=date(2026, 3, 1),
        estimated_value_cents=200_000,
        win_probability_bp=2000,
    )
    for tender, outcome in ((won, "won"), (lost, "lost")):
        submit_tender(db, actor=actor, tender_id=tender["id"], submitted_on=date(2026, 2, 20))
        decide_tender(
            db,
            actor=actor,
            tender_id=tender["id"],
            outcome=outcome,
            decided_on=date(2026, 3, 15),
            loss_reason="price" if outcome == "lost" else None,
        )
    pipeline = pipeline_report(db, as_of=date(2026, 4, 15))
    assert pipeline["open_count"] == 1
    assert pipeline["weighted_value_cents"] == 250_000
    assert pipeline["overdue_count"] == 1
    deadlines = deadline_report(db, as_of=date(2026, 4, 1), within_days=14)
    assert [t["id"] for t in deadlines["tenders"]] == [open_tender["id"]]
    assert deadlines["tenders"][0]["days_remaining"] == 9
    assert deadlines["tenders"][0]["overdue"] is False
    report = win_loss_report(db)
    assert report["decided_count"] == 2
    assert report["win_rate_bp"] == 5000
    assert report["won_value_cents"] == 800_000
    assert report["average_probability_won_bp"] == 6000
    assert report["average_probability_lost_bp"] == 2000
    assert report["loss_reasons"] == [{"reason": "price", "count": 1}]
