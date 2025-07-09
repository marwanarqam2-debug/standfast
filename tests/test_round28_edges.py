"""Round-28 edge cases: bind extensions, guards, audit/onboarding."""

from __future__ import annotations

import argparse
from datetime import date

import pytest

from standfast.cli_args import bind, payment_terms_from_args, tax_rate_from_args
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.onboarding import open_case, record_check
from standfast.quality_audit_findings import add_finding
from standfast.quality_audits import schedule_audit
from standfast.settings import set_setting
from standfast.store import Database
from standfast.validate import require_date_not_before, require_segregated

D = date.fromisoformat


def _args(**kwargs: object) -> argparse.Namespace:
    return argparse.Namespace(**kwargs)


def test_bind_db_transforms_and_money_field_names() -> None:
    def func(db, *, tariff, amount_cents):
        return db, tariff, amount_cents

    handler = bind(
        func,
        money=("amount_cents",),
        rename={"amount_cents": "amount"},
        db_transforms={"tariff": lambda db, args: f"tariff-for-{db}"},
    )
    assert handler("yard", _args(amount="12.34"), lambda a: "sam") == (
        "yard",
        "tariff-for-yard",
        1234,
    )
    with pytest.raises(ValidationError) as exc:
        handler("yard", _args(amount="lots"), lambda a: "sam")
    assert "amount" in str(exc.value)


def test_tax_and_terms_defaults(db: Database, actor: str) -> None:
    set_setting(db, actor=actor, key="defaults.tax_rate_basis_points", value=500)
    assert tax_rate_from_args(db, _args(tax_rate_bp=None)) == 500
    assert tax_rate_from_args(db, _args(tax_rate_bp=2000)) == 2000
    assert payment_terms_from_args(db, _args(payment_terms_days=14)) == 14
    assert payment_terms_from_args(db, _args(payment_terms_days=None)) > 0


def test_guard_helpers_preserve_codes_and_types() -> None:
    require_date_not_before(D("2026-12-26"), None, "unused", code="x")
    require_date_not_before(D("2026-12-26"), "2026-12-26", "unused", code="x")
    with pytest.raises(ValidationError) as exc:
        require_date_not_before(D("2026-12-25"), "2026-12-26", "too early", code="early")
    assert exc.value.code == "early"
    require_segregated("sam", "jo", "unused", code="seg")
    with pytest.raises(ConflictError):
        require_segregated("sam", "sam", "same", code="seg")
    with pytest.raises(StateError):
        require_segregated("sam", "sam", "same", code="seg", error=StateError)


def test_finding_requires_in_progress_and_links_exist(db: Database) -> None:
    audit = schedule_audit(
        db,
        actor="jo",
        title="Yard",
        scope_kind="process",
        process_name="yard",
        auditor="sam",
        scheduled_on=D("2026-12-28"),
        due_on=D("2026-12-30"),
    )
    with pytest.raises(StateError):
        add_finding(
            db,
            actor="sam",
            audit_id=audit["id"],
            category="storage",
            severity="minor",
            description="too soon",
        )


def test_onboarding_site_details_need_name(db: Database) -> None:
    with pytest.raises(ValidationError) as exc:
        open_case(
            db,
            actor="jo",
            company_name="Acme",
            opened_on=D("2026-12-26"),
            site_address="1 River Road",
        )
    assert exc.value.code == "onboarding_site_name_required"
    case = open_case(db, actor="jo", company_name="Acme", opened_on=D("2026-12-26"))
    with pytest.raises(ValidationError) as exc:
        record_check(
            db,
            actor="sam",
            case_id=case["id"],
            check_kind="credit_check",
            outcome="pass",
            detail="clean",
            checked_on=D("2026-12-25"),
        )
    assert exc.value.code == "onboarding_check_early"
