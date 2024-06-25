"""Testing, fleet and request ops reminders queue once."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component
from standfast.notification_generators import run_ops_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.notifications import list_notifications
from standfast.settings import set_setting
from standfast.store import Database
from standfast.testing import create_regime

DAY = date(2026, 12, 25)


def _setup(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")


def test_component_test_due_reminder(db: Database, actor: str) -> None:
    _setup(db, actor)
    codes = {row["code"] for row in list_templates(db)}
    assert len(codes) == 21
    assert "component_test_due" in codes
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=100,
    )
    create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    result = run_ops_reminders(db, actor=actor, as_of=DAY)
    again = run_ops_reminders(db, actor=actor, as_of=DAY)
    assert result["queued"] >= 1
    assert again["queued"] == 0
    queued = [row for row in list_notifications(db) if row["template_code"] == "component_test_due"]
    assert len(queued) == 1
    assert "TUBE-48-3M" in queued[0]["variables_json"]
