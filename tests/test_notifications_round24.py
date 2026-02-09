"""Audit reminders: segregation findings and dormant actors (25 templates)."""

from __future__ import annotations

from datetime import date

from standfast.notification_audit import run_audit_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.settings import set_setting
from standfast.store import Database

DAY = date(2026, 3, 2)


def setup(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    with db.transaction() as conn:
        for action in ("stocktake.submit", "stocktake.approve"):
            conn.execute(
                "INSERT INTO audit_log (actor, action, entity_type, entity_id,"
                " detail, created_at) VALUES ('alice', ?, 'stocktake', 7, '{}',"
                " '2026-01-01T00:00:00')",
                (action,),
            )
        conn.execute(
            "INSERT INTO audit_log (actor, action, entity_type, entity_id,"
            " detail, created_at) VALUES ('old-timer', 'customer.create',"
            " 'customer', 99, '{}', '2025-01-01T00:00:00')"
        )


def test_audit_reminders_queue_once_per_month(db: Database, actor: str) -> None:
    assert len(list_templates(db)) == 0
    setup(db, actor)
    assert len(list_templates(db)) == 45
    first = run_audit_reminders(db, actor=actor, as_of=DAY)
    assert first["queued"] == 2
    second = run_audit_reminders(db, actor=actor, as_of=DAY)
    assert second["queued"] == 0
    assert second["already_queued"] == 2
    next_month = run_audit_reminders(db, actor=actor, as_of=date(2026, 4, 1))
    assert next_month["queued"] == 2


def test_audit_reminders_skip_without_company_email(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO audit_log (actor, action, entity_type, entity_id,"
            " detail, created_at) VALUES ('old-timer', 'customer.create',"
            " 'customer', 99, '{}', '2025-01-01T00:00:00')"
        )
    result = run_audit_reminders(db, actor=actor, as_of=DAY)
    assert result["queued"] == 0
    assert result["skipped_no_recipient"] == 1
