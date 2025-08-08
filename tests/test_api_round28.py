"""API methods for quality audits and onboarding; metrics sections."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc

from standfast.analytics.metrics import collect_metrics
from standfast.store import Database


def test_round28_methods(db: Database, actor: str) -> None:
    status, envelope = rpc(
        db,
        "quality_audit.schedule",
        {
            "title": "Goods-in",
            "scope_kind": "process",
            "process_name": "goods-in",
            "auditor": actor,
            "scheduled_on": "2026-12-28",
            "due_on": "2026-12-30",
        },
        actor="jo",
    )
    assert status == 200, envelope
    audit_id = envelope["result"]["id"]
    status, envelope = rpc(
        db,
        "quality_audit.start",
        {"id": audit_id, "started_on": "2026-12-28"},
        actor=actor,
    )
    assert status == 200, envelope
    status, envelope = rpc(
        db,
        "quality_audit.finding_add",
        {
            "id": audit_id,
            "category": "storage",
            "severity": "minor",
            "description": "labels faded",
        },
        actor=actor,
    )
    assert status == 200, envelope
    status, envelope = rpc(db, "quality_audit.get", {"id": audit_id})
    assert status == 200 and len(envelope["result"]["findings"]) == 1
    status, envelope = rpc(db, "quality_audit.summary", {"as_of": "2026-12-29"})
    assert status == 200 and envelope["result"]["open_critical_findings"] == 0

    status, envelope = rpc(
        db,
        "onboarding.open",
        {"company_name": "Acme", "opened_on": "2026-12-26"},
        actor="jo",
    )
    assert status == 200, envelope
    case_id = envelope["result"]["id"]
    for kind in ("credit_check", "insurance_certificate", "site_survey"):
        status, envelope = rpc(
            db,
            "onboarding.check",
            {
                "id": case_id,
                "check_kind": kind,
                "outcome": "pass",
                "detail": "clean",
                "checked_on": "2026-12-27",
            },
            actor=actor,
        )
        assert status == 200, envelope
    status, envelope = rpc(
        db,
        "onboarding.approve",
        {"id": case_id, "approved_on": "2026-12-28"},
        actor=actor,
    )
    assert status == 200, envelope
    status, envelope = rpc(
        db,
        "onboarding.activate",
        {"id": case_id, "activated_on": "2026-12-29"},
        actor=actor,
    )
    assert status == 200, envelope
    assert envelope["result"]["customer"]["name"] == "Acme"
    status, envelope = rpc(db, "onboarding.summary", {"as_of": "2026-12-29"})
    assert status == 200 and envelope["result"]["by_status"]["activated"] == 1


def test_metrics_round28_sections(db: Database, actor: str) -> None:
    rpc(
        db,
        "quality_audit.schedule",
        {
            "title": "Goods-in",
            "scope_kind": "process",
            "process_name": "goods-in",
            "auditor": actor,
            "scheduled_on": "2026-12-28",
            "due_on": "2026-12-30",
        },
        actor="jo",
    )
    rpc(
        db,
        "onboarding.open",
        {"company_name": "Acme", "opened_on": "2026-12-26"},
        actor="jo",
    )
    metrics = collect_metrics(db, as_of=date(2026, 12, 29))
    assert metrics["quality_audits"]["by_status"]["scheduled"] == 1
    assert metrics["quality_audits"]["open_findings"] == 0
    assert metrics["onboarding"]["by_status"]["open"] == 1
    assert metrics["onboarding"]["live_cases"] == 1
    assert metrics["schema_version"] == 55
