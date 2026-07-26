"""Approval and data-quality reminder generators (42 templates)."""

from __future__ import annotations

from datetime import date

from standfast.approvals import create_chain
from standfast.catalogue import create_customer
from standfast.data_quality import create_rule, run_rules
from standfast.notification_operations import run_approval_reminders
from standfast.notification_quality import run_data_quality_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import set_setting
from standfast.store import Database


def test_templates_installed(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    codes = {t["code"] for t in list_templates(db)}
    assert len(codes) == 53
    assert {"approval_expiring", "data_quality_violations"} <= codes


def test_approval_reminders_idempotent(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    customer = create_customer(db, actor=actor, name="Acme")
    create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise",
        steps=["role:manager"],
        requested_on=date(2026, 12, 27),
        expires_on=date(2026, 12, 29),
        amount_cents=500_000,
    )
    first = run_approval_reminders(db, actor=actor, as_of=date(2026, 12, 28))
    assert first["queued"] == 1
    second = run_approval_reminders(db, actor=actor, as_of=date(2026, 12, 28))
    assert second["queued"] == 0
    assert second["already_queued"] == 1


def test_data_quality_reminders_once_per_run(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    create_customer(db, actor=actor, name="No Email Ltd")
    create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Email",
        check_kind="customer_missing_email",
        severity="error",
    )
    run_rules(db, actor=actor, run_on=date(2026, 12, 27))
    first = run_data_quality_reminders(db, actor=actor, as_of=date(2026, 12, 28))
    assert first["queued"] == 1
    second = run_data_quality_reminders(db, actor=actor, as_of=date(2026, 12, 29))
    assert second["queued"] == 0
    assert second["already_queued"] == 1
