"""Export includes quality audits and onboarding (132 entities)."""

from __future__ import annotations

from datetime import date

from standfast.data_export import export_json
from standfast.onboarding import open_case, record_check
from standfast.quality_audit_findings import add_action, add_finding
from standfast.quality_audits import schedule_audit, start_audit
from standfast.store import Database

D = date.fromisoformat


def test_export_includes_round28(db: Database, actor: str) -> None:
    audit = schedule_audit(
        db,
        actor="jo",
        title="Goods-in",
        scope_kind="process",
        process_name="goods-in",
        auditor=actor,
        scheduled_on=D("2026-12-28"),
        due_on=D("2026-12-30"),
    )
    start_audit(db, actor=actor, audit_id=audit["id"], started_on=D("2026-12-28"))
    finding = add_finding(
        db,
        actor=actor,
        audit_id=audit["id"],
        category="storage",
        severity="minor",
        description="labels faded",
    )
    add_action(
        db,
        actor=actor,
        finding_id=finding["id"],
        description="relabel",
        owner="jo",
        due_on=D("2027-01-05"),
    )
    case = open_case(db, actor="jo", company_name="Acme", opened_on=D("2026-12-26"))
    record_check(
        db,
        actor=actor,
        case_id=case["id"],
        check_kind="credit_check",
        outcome="pass",
        detail="clean",
        checked_on=D("2026-12-27"),
    )
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    assert envelope["counts"]["quality_audits"] == 1
    assert envelope["counts"]["quality_audit_findings"] == 1
    assert envelope["counts"]["quality_corrective_actions"] == 1
    assert envelope["counts"]["onboarding_cases"] == 1
    assert envelope["counts"]["onboarding_checks"] == 1
    assert "audit_log" not in envelope["counts"]
