"""Doctor checks for quality audits and onboarding."""

from __future__ import annotations

from datetime import date

from standfast.doctor import doctor_report
from standfast.onboarding import activate_case, approve_case, open_case, record_check
from standfast.quality_audit_findings import add_finding
from standfast.quality_audits import schedule_audit, start_audit
from standfast.store import Database

D = date.fromisoformat


def _problems(db: Database) -> set[str]:
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    return {c["name"] for c in report["checks"] if c["status"] == "problem"}


def test_doctor_round28_clean(db: Database, actor: str) -> None:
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
    add_finding(
        db,
        actor=actor,
        audit_id=audit["id"],
        category="storage",
        severity="minor",
        description="labels faded",
    )
    case = open_case(db, actor="jo", company_name="Acme", opened_on=D("2026-12-26"))
    for kind in ("credit_check", "insurance_certificate", "site_survey"):
        record_check(
            db,
            actor=actor,
            case_id=case["id"],
            check_kind=kind,
            outcome="pass",
            detail="clean",
            checked_on=D("2026-12-27"),
        )
    approve_case(db, actor=actor, case_id=case["id"], approved_on=D("2026-12-28"))
    activate_case(db, actor=actor, case_id=case["id"], activated_on=D("2026-12-29"))
    assert _problems(db) == set()


def test_doctor_round28_dirty(db: Database, actor: str) -> None:
    # Bypass the service layer the way a corrupt restore might:
    # a closed audit over an open finding, an approved case with
    # no checks. Schema CHECKs allow both; doctor must not.
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO quality_audits (reference, title, scope_kind,"
            " process_name, auditor, scheduled_on, due_on, status, started_on,"
            " started_by, completed_on, completed_by, closed_on, closed_by,"
            " created_by, created_at) VALUES ('QA-000001', 'x', 'process',"
            " 'p', 'sam', '2026-12-28', '2026-12-30', 'closed', '2026-12-28',"
            " 'sam', '2026-12-29', 'sam', '2026-12-30', 'jo', 'jo',"
            " '2026-12-26T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO quality_audit_findings (reference, audit_id, category,"
            " severity, description, raised_by, raised_at) VALUES"
            " ('QF-000001', 1, 'storage', 'major', 'x', 'sam',"
            " '2026-12-28T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO onboarding_cases (reference, company_name, status,"
            " opened_by, opened_on, approved_by, approved_on, created_at)"
            " VALUES ('OB-000001', 'Acme', 'approved', 'jo', '2026-12-26',"
            " 'sam', '2026-12-27', '2026-12-26T00:00:00+00:00')"
        )
    problems = _problems(db)
    assert "quality_audit_closure_coherence" in problems
    assert "onboarding_approval_coherence" in problems
