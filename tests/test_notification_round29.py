"""Round-29 reminders: late phases, exhausted waivers, failed checks."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.load_checks import record_load_check
from standfast.notification_operations import (
    run_load_check_reminders,
    run_programme_reminders,
)
from standfast.notification_templates import install_default_templates, list_templates
from standfast.programme_phases import add_phase
from standfast.programmes import create_programme
from standfast.settings import set_setting
from standfast.store import Database

D = date.fromisoformat


def _prepare(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")


def test_templates_installed(db: Database, actor: str) -> None:
    _prepare(db, actor)
    codes = {t["code"] for t in list_templates(db)}
    assert len(codes) == 49
    assert {
        "programme_phase_late",
        "waiver_aggregate_exhausted",
        "load_check_failed",
    } <= codes


def test_programme_phase_late_reminders_idempotent(db: Database, actor: str) -> None:
    _prepare(db, actor)
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    programme = create_programme(
        db,
        actor=actor,
        customer_id=customer_id,
        title="Rollout",
        starts_on=D("2027-01-04"),
        target_end_on=D("2027-01-31"),
    )
    add_phase(
        db,
        actor=actor,
        programme_id=int(programme["id"]),
        name="Erect",
        planned_start_on=D("2027-01-04"),
        duration_days=5,
    )
    first = run_programme_reminders(db, actor=actor, as_of=D("2027-01-20"))
    assert first["queued"] == 1
    again = run_programme_reminders(db, actor=actor, as_of=D("2027-01-20"))
    assert again["queued"] == 0
    assert again["already_queued"] == 1


def test_failed_load_check_reminder_once(db: Database, actor: str) -> None:
    _prepare(db, actor)
    record_load_check(
        db,
        actor=actor,
        title="Bay 1",
        checked_on=D("2027-01-18"),
        total_load_kg="10000",
        leg_count=10,
        ground_bearing_kpa="100",
        tie_duty_class="medium",
        tie_count=1,
        facade_area_m2="100",
        wind_speed_ms="20",
        solidity_bp=5000,
    )
    first = run_load_check_reminders(db, actor=actor, as_of=D("2027-01-20"))
    assert first["queued"] == 1
    again = run_load_check_reminders(db, actor=actor, as_of=D("2027-01-21"))
    assert again["queued"] == 0
