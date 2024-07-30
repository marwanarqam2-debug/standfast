"""Request ageing and SLA reports."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.request_reports import ageing_report, ageing_summary, sla_report
from standfast.requests import complete_request, create_request
from standfast.store import Database

DAY = date(2026, 12, 25)


def _seed(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    return int(customer["id"])


def test_ageing_report_buckets_and_breach(db: Database, actor: str) -> None:
    customer_id = _seed(db, actor)
    create_request(
        db,
        actor=actor,
        customer_id=customer_id,
        kind="repair",
        title="Old",
        requested_on=date(2026, 11, 20),
        priority="urgent",
    )
    create_request(
        db,
        actor=actor,
        customer_id=customer_id,
        kind="inspection",
        title="New",
        requested_on=date(2026, 12, 24),
    )
    rows = ageing_report(db, as_of=DAY)
    assert [row["title"] for row in rows] == ["Old", "New"]
    assert rows[0]["age_days"] == 35
    assert rows[0]["age_bucket"] == "31+"
    assert rows[0]["sla_state"] == "breached"
    assert rows[1]["age_bucket"] == "0-2"
    assert rows[1]["sla_state"] == "within_sla"
    summary = {row["age_bucket"]: row for row in ageing_summary(db, as_of=DAY)}
    assert summary["31+"]["open"] == 1
    assert summary["31+"]["breached"] == 1
    assert summary["31+"]["urgent"] == 1
    assert summary["0-2"]["open"] == 1


def test_sla_report_attainment_exact(db: Database, actor: str) -> None:
    customer_id = _seed(db, actor)
    met = create_request(
        db,
        actor=actor,
        customer_id=customer_id,
        kind="repair",
        title="Met",
        requested_on=date(2026, 12, 1),
    )
    complete_request(db, actor=actor, request_id=met["id"], completed_on=date(2026, 12, 3))
    missed = create_request(
        db,
        actor=actor,
        customer_id=customer_id,
        kind="repair",
        title="Missed",
        requested_on=date(2026, 12, 1),
    )
    complete_request(db, actor=actor, request_id=missed["id"], completed_on=date(2026, 12, 10))
    create_request(
        db,
        actor=actor,
        customer_id=customer_id,
        kind="repair",
        title="Breached",
        requested_on=date(2026, 12, 1),
    )
    create_request(
        db,
        actor=actor,
        customer_id=customer_id,
        kind="repair",
        title="Open ok",
        requested_on=date(2026, 12, 24),
    )
    rows = {
        row["kind"]: row
        for row in sla_report(
            db,
            period_start=date(2026, 12, 1),
            period_end=date(2026, 12, 31),
            as_of=DAY,
        )
    }
    repair = rows["repair"]
    assert repair["total"] == 4
    assert repair["sla_met"] == 1
    assert repair["sla_missed"] == 1
    assert repair["sla_breached_open"] == 1
    assert repair["sla_attainment_bp"] == 3333
    assert rows["extend"]["total"] == 0
    assert rows["extend"]["sla_attainment_bp"] is None
