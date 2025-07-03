"""Customer onboarding: checks, segregation, atomic activation."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.onboarding import (
    activate_case,
    approve_case,
    get_case,
    list_cases,
    onboarding_summary,
    open_case,
    record_check,
    reject_case,
    withdraw_case,
)
from standfast.store import Database, fetch_all

D = date.fromisoformat


def _case(db: Database) -> dict:
    return open_case(
        db,
        actor="jo",
        company_name="Acme Scaffolds Ltd",
        opened_on=D("2026-12-26"),
        contact_name="Pat",
        email="pat@acme.example",
        requested_credit_limit_cents=500_000,
        payment_terms_days=30,
        site_name="Riverside yard",
        site_address="1 River Road",
    )


def _pass_all(db: Database, case_id: int) -> None:
    for kind in ("credit_check", "insurance_certificate", "site_survey"):
        record_check(
            db,
            actor="sam",
            case_id=case_id,
            check_kind=kind,
            outcome="pass",
            detail=f"{kind} satisfactory",
            checked_on=D("2026-12-27"),
        )


def test_activation_creates_customer_and_site_atomically(db: Database) -> None:
    case = _case(db)
    assert case["reference"] == "OB-000001" and case["status"] == "open"
    with db.read() as conn:
        assert fetch_all(conn, "SELECT * FROM customers") == []
    _pass_all(db, case["id"])
    assert get_case(db, case["id"])["check_status"] == {
        "credit_check": "pass",
        "insurance_certificate": "pass",
        "site_survey": "pass",
    }
    # opener cannot approve their own case
    with pytest.raises(ConflictError) as exc:
        approve_case(db, actor="jo", case_id=case["id"], approved_on=D("2026-12-28"))
    assert exc.value.code == "onboarding_approve_segregated"
    approve_case(db, actor="sam", case_id=case["id"], approved_on=D("2026-12-28"))
    activated = activate_case(db, actor="sam", case_id=case["id"], activated_on=D("2026-12-29"))
    assert activated["status"] == "activated"
    assert activated["customer"]["name"] == "Acme Scaffolds Ltd"
    assert activated["customer"]["credit_limit_cents"] == 500_000
    assert activated["site_id"] is not None
    with db.read() as conn:
        sites = fetch_all(conn, "SELECT * FROM sites")
        assert len(sites) == 1 and sites[0]["name"] == "Riverside yard"
        actions = [
            row["action"] for row in fetch_all(conn, "SELECT action FROM audit_log ORDER BY id")
        ]
    assert "customer.create" in actions and "site.create" in actions
    assert "onboarding.activate" in actions
    # activation is once-only
    with pytest.raises(StateError):
        activate_case(db, actor="sam", case_id=case["id"], activated_on=D("2026-12-30"))
    assert list_cases(db, status="activated")[0]["reference"] == "OB-000001"


def test_failed_check_blocks_then_rerun_supersedes(db: Database) -> None:
    case = _case(db)
    record_check(
        db,
        actor="sam",
        case_id=case["id"],
        check_kind="credit_check",
        outcome="fail",
        detail="two county judgments",
        checked_on=D("2026-12-27"),
    )
    record_check(
        db,
        actor="sam",
        case_id=case["id"],
        check_kind="insurance_certificate",
        outcome="pass",
        detail="cert seen",
        checked_on=D("2026-12-27"),
    )
    record_check(
        db,
        actor="sam",
        case_id=case["id"],
        check_kind="site_survey",
        outcome="waived",
        detail="existing yard, surveyed last year",
        evidence_ref="SURVEY-2025-114",
        checked_on=D("2026-12-27"),
    )
    with pytest.raises(StateError) as exc:
        approve_case(db, actor="sam", case_id=case["id"], approved_on=D("2026-12-28"))
    assert exc.value.code == "onboarding_checks_incomplete"
    assert "credit_check" in str(exc.value)
    # re-run supersedes; the failure stays on the record
    record_check(
        db,
        actor="sam",
        case_id=case["id"],
        check_kind="credit_check",
        outcome="pass",
        detail="judgments settled, verified",
        checked_on=D("2026-12-28"),
    )
    approve_case(db, actor="sam", case_id=case["id"], approved_on=D("2026-12-28"))
    full = get_case(db, case["id"])
    assert [c["outcome"] for c in full["checks"]].count("fail") == 1
    assert full["check_status"]["credit_check"] == "pass"


def test_waiver_needs_evidence(db: Database) -> None:
    case = _case(db)
    with pytest.raises(ValidationError) as exc:
        record_check(
            db,
            actor="sam",
            case_id=case["id"],
            check_kind="credit_check",
            outcome="waived",
            detail="known payer",
            checked_on=D("2026-12-27"),
        )
    assert exc.value.code == "onboarding_waiver_evidence_required"


def test_reject_and_withdraw_create_nothing(db: Database) -> None:
    case = _case(db)
    with pytest.raises(ConflictError):
        reject_case(
            db,
            actor="jo",
            case_id=case["id"],
            rejected_on=D("2026-12-27"),
            reason="self",
        )
    rejected = reject_case(
        db,
        actor="sam",
        case_id=case["id"],
        rejected_on=D("2026-12-27"),
        reason="credit risk too high",
    )
    assert rejected["status"] == "rejected"
    other = _case(db)
    with pytest.raises(ConflictError) as exc:
        withdraw_case(db, actor="sam", case_id=other["id"], reason="not mine")
    assert exc.value.code == "onboarding_withdraw_not_opener"
    withdraw_case(db, actor="jo", case_id=other["id"], reason="customer went quiet")
    with db.read() as conn:
        assert fetch_all(conn, "SELECT * FROM customers") == []


def test_summary_rates(db: Database) -> None:
    empty = onboarding_summary(db, as_of=D("2026-12-26"))
    assert empty["approval_rate_bp"] is None
    case = _case(db)
    _pass_all(db, case["id"])
    approve_case(db, actor="sam", case_id=case["id"], approved_on=D("2026-12-28"))
    summary = onboarding_summary(db, as_of=D("2026-12-29"))
    assert summary["by_status"]["approved"] == 1
    assert summary["approval_rate_bp"] == 10_000
    assert summary["checks"]["credit_check"]["pass"] == 1
