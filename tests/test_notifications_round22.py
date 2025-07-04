"""Payroll and erection ops reminders queue once."""

from __future__ import annotations

from datetime import date

from standfast.notification_generators import run_ops_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.notifications import list_notifications
from standfast.payroll import create_pay_run
from standfast.settings import set_setting
from standfast.store import Database
from test_erection_lifecycle import _active_plan
from test_payroll import MONDAY, approved_sheet


def test_payroll_and_erection_reminders(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    codes = {row["code"] for row in list_templates(db)}
    assert len(codes) == 35
    assert {"payroll_due", "erection_step_due"} <= codes
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    approved_sheet(db)
    create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    _active_plan(db)
    result = run_ops_reminders(db, actor=actor, as_of=date(2026, 2, 5))
    again = run_ops_reminders(db, actor=actor, as_of=date(2026, 2, 5))
    assert result["queued"] >= 2
    assert again["queued"] == 0
    queued = {row["template_code"] for row in list_notifications(db)}
    assert {"payroll_due", "erection_step_due"} <= queued
