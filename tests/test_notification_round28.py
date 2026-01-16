"""Round-28 reminder generators: corrective actions, onboarding."""

from __future__ import annotations

from datetime import date

from standfast.notification_operations import (
    run_corrective_action_reminders,
    run_onboarding_reminders,
)
from standfast.notification_templates import install_default_templates, list_templates
from standfast.onboarding import open_case
from standfast.quality_audit_findings import add_action, add_finding
from standfast.quality_audits import schedule_audit, start_audit
from standfast.settings import set_setting
from standfast.store import Database

D = date.fromisoformat


def _prepare(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")


def test_templates_installed(db: Database, actor: str) -> None:
    _prepare(db, actor)
    codes = {t["code"] for t in list_templates(db)}
    assert len(codes) == 45
    assert {"corrective_action_overdue", "onboarding_stale"} <= codes


def test_corrective_action_reminders_idempotent(db: Database, actor: str) -> None:
    _prepare(db, actor)
    audit = schedule_audit(
        db,
        actor="jo",
        title="Goods-in",
        scope_kind="process",
        process_name="goods-in",
        auditor=actor,
        scheduled_on=D("2026-12-20"),
        due_on=D("2026-12-22"),
    )
    start_audit(db, actor=actor, audit_id=audit["id"], started_on=D("2026-12-20"))
    finding = add_finding(
        db,
        actor=actor,
        audit_id=audit["id"],
        category="storage",
        severity="major",
        description="tubes on walkway",
    )
    add_action(
        db,
        actor=actor,
        finding_id=finding["id"],
        description="clear walkway",
        owner="jo",
        due_on=D("2026-12-24"),
    )
    first = run_corrective_action_reminders(db, actor=actor, as_of=D("2026-12-26"))
    second = run_corrective_action_reminders(db, actor=actor, as_of=D("2026-12-26"))
    assert first["queued"] == 1
    assert second["queued"] == 0


def test_onboarding_reminders_only_stale(db: Database, actor: str) -> None:
    _prepare(db, actor)
    open_case(db, actor="jo", company_name="Old Co", opened_on=D("2026-12-01"))
    open_case(db, actor="jo", company_name="New Co", opened_on=D("2026-12-25"))
    result = run_onboarding_reminders(db, actor=actor, as_of=D("2026-12-26"))
    assert result["queued"] == 1
    again = run_onboarding_reminders(db, actor=actor, as_of=D("2026-12-26"))
    assert again["queued"] == 0
