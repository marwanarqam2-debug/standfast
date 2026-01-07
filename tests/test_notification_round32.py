"""Lifecycle replacement-due reminders: queueing and dedupe."""

from __future__ import annotations

import json
from datetime import date

from tests.conftest import CliRunner

from standfast.catalogue import create_component
from standfast.lifecycle import record_lifecycle_event, set_expected_life
from standfast.notification_operations import run_lifecycle_reminders
from standfast.notification_template_defaults import DEFAULT_TEMPLATES
from standfast.notification_templates import install_default_templates
from standfast.settings import set_setting
from standfast.store import Database


def test_lifecycle_template_registered() -> None:
    codes = [template[0] for template in DEFAULT_TEMPLATES]
    assert len(codes) == 43
    assert "lifecycle_replacement_due" in codes


def _seed(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=10,
        replacement_cost_cents=1_200,
    )
    record_lifecycle_event(
        db,
        actor=actor,
        sku="TUBE-48",
        kind="acquired",
        quantity=10,
        occurred_on=date(2016, 1, 1),
        unit_cost_cents=900,
    )
    set_expected_life(db, actor=actor, sku="TUBE-48", years=10)


def test_lifecycle_reminders_queue_once_per_week(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    _seed(db, actor)
    first = run_lifecycle_reminders(db, actor=actor, as_of=date(2026, 6, 1))
    assert first["queued"] == 1
    second = run_lifecycle_reminders(db, actor=actor, as_of=date(2026, 6, 3))
    assert second["queued"] == 0
    assert second["already_queued"] == 1
    next_week = run_lifecycle_reminders(db, actor=actor, as_of=date(2026, 6, 8))
    assert next_week["queued"] == 1


def test_lifecycle_reminders_cli(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    assert cli("notify", "install-defaults")[0] == 0
    assert cli("settings", "set", "company.email", "ops@example.invalid")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-48",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "10",
            "--replacement-cost",
            "12",
        )[0]
        == 0
    )
    assert (
        cli(
            "lifecycle",
            "record",
            "--sku",
            "TUBE-48",
            "--kind",
            "acquired",
            "--quantity",
            "10",
            "--occurred-on",
            "2016-01-01",
        )[0]
        == 0
    )
    assert cli("lifecycle", "set-life", "--sku", "TUBE-48", "--years", "10")[0] == 0
    code, out, err = cli("notify", "lifecycle-reminders", "--as-of", "2026-06-01", as_json=True)
    assert code == 0, err
    assert json.loads(out)["queued"] == 1
