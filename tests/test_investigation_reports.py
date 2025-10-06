"""Investigation reports: summary rates, root causes, ageing."""

from __future__ import annotations

from datetime import date

from standfast.incidents import record_incident
from standfast.investigation_actions import (
    add_recommendation,
)
from standfast.investigation_reports import (
    investigation_ageing,
    investigation_summary,
    root_cause_report,
)
from standfast.investigations import (
    add_evidence,
    conclude_investigation,
    open_investigation,
    sign_off_investigation,
)
from standfast.store import Database


def _signed(db: Database, actor: str, category: str, day: int) -> None:
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 12, day),
        severity="major",
        description=f"Incident {day}",
        reported_by="Jo Mercer",
        reported_on=date(2026, 12, day),
        lost_time=True,
        lost_days=3,
    )
    investigation = open_investigation(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        title=f"Investigation {day}",
        lead_investigator="lee",
        opened_on=date(2026, 12, day),
        due_on=date(2027, 1, 15),
    )
    investigation_id = int(investigation["id"])
    add_evidence(
        db,
        actor=actor,
        investigation_id=investigation_id,
        kind="record",
        description="Inspection record",
        collected_by="lee",
        collected_on=date(2026, 12, day),
    )
    conclude_investigation(
        db,
        actor="lee",
        investigation_id=investigation_id,
        root_cause_category=category,
        root_cause_detail="Detail",
        findings_summary="Findings",
        concluded_on=date(2026, 12, 28),
    )
    sign_off_investigation(
        db, actor="pat", investigation_id=investigation_id, signed_off_on=date(2026, 12, 29)
    )


def test_empty_reports_are_null_not_zero(db: Database) -> None:
    summary = investigation_summary(db, as_of=date(2027, 1, 1))
    assert summary["live"] == 0
    assert summary["signoff_rate_bp"] is None
    assert summary["signoff_denominator"] == 0
    causes = root_cause_report(db)
    assert causes["total"] == 0
    assert all(row["share_bp"] is None for row in causes["categories"])


def test_summary_and_root_cause_shares(db: Database, actor: str) -> None:
    _signed(db, actor, "procedure", 10)
    _signed(db, actor, "procedure", 11)
    _signed(db, actor, "training", 12)
    # a major incident with no investigation is counted
    record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 12, 13),
        severity="major",
        description="Uninvestigated",
        reported_by="Jo Mercer",
        reported_on=date(2026, 12, 13),
        lost_time=True,
        lost_days=1,
    )
    summary = investigation_summary(db, as_of=date(2027, 1, 1))
    assert summary["by_status"]["signed_off"] == 3
    assert summary["signoff_rate_bp"] == 10000
    assert summary["evidence_items"] == 3
    assert summary["major_incidents_without_investigation"] == 1
    causes = root_cause_report(db)
    by_category = {row["category"]: row for row in causes["categories"]}
    assert by_category["procedure"]["count"] == 2
    assert by_category["procedure"]["share_bp"] == 6667
    assert by_category["training"]["share_bp"] == 3333
    assert by_category["equipment"]["share_bp"] == 0


def test_ageing_lists_live_and_undecided(db: Database, actor: str) -> None:
    incident = record_incident(
        db,
        actor=actor,
        occurred_on=date(2026, 12, 1),
        severity="moderate",
        description="Slip",
        reported_by="Jo Mercer",
        reported_on=date(2026, 12, 1),
    )
    investigation = open_investigation(
        db,
        actor=actor,
        incident_id=int(incident["id"]),
        title="Slip investigation",
        lead_investigator="lee",
        opened_on=date(2026, 12, 2),
        due_on=date(2026, 12, 20),
    )
    add_recommendation(
        db,
        actor="lee",
        investigation_id=int(investigation["id"]),
        description="Retrain",
        owner="pat",
        due_on=date(2026, 12, 25),
    )
    ageing = investigation_ageing(db, as_of=date(2027, 1, 1))
    assert ageing["live_count"] == 1
    assert ageing["overdue_count"] == 1
    assert ageing["live_investigations"][0]["age_days"] == 30
    assert ageing["undecided_count"] == 1
    assert ageing["overdue_recommendation_count"] == 1
