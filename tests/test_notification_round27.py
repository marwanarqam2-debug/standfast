"""Round-27 reminder generators: weather, overcommitment, disposal."""

from __future__ import annotations

from datetime import date

from tests.test_disposal import _asset
from tests.test_subcontractor_depth import seed

from standfast.catalogue import create_customer
from standfast.disposal import add_asset_item, create_lot, open_lot
from standfast.jobs import schedule_job
from standfast.notification_operations import (
    run_capacity_overcommit_reminders,
    run_disposal_reminders,
    run_weather_reminders,
)
from standfast.notification_templates import install_default_templates
from standfast.settings import set_setting
from standfast.store import Database
from standfast.subcontractor_capacity import set_capacity
from standfast.subcontractor_work import issue_work_order
from standfast.weather import record_weather

AS_OF = date(2026, 12, 26)


def _prepare(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")


def test_weather_reminders_idempotent(db: Database, actor: str) -> None:
    _prepare(db, actor)
    customer = create_customer(db, actor=actor, name="Acme")
    schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 12, 27),
        start_time="08:00",
        end_time="16:00",
        customer_id=int(customer["id"]),
    )
    record_weather(
        db,
        actor=actor,
        kind="forecast",
        valid_date=date(2026, 12, 27),
        condition="storm",
        wind_kmh=65,
        gust_kmh=90,
    )
    first = run_weather_reminders(db, actor=actor, as_of=AS_OF)
    assert first["queued"] == 1
    second = run_weather_reminders(db, actor=actor, as_of=AS_OF)
    assert second["queued"] == 0


def test_overcommit_and_disposal_reminders(db: Database, actor: str) -> None:
    _prepare(db, actor)
    sub_id, hire_id = seed(db, actor)
    set_capacity(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        capacity_date=date(2026, 12, 28),
        crews_available=0,
    )
    issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="erect",
        agreed_price_cents=100_000,
        scheduled_date=date(2026, 12, 28),
        hire_id=hire_id,
    )
    result = run_capacity_overcommit_reminders(db, actor=actor, as_of=AS_OF)
    assert result["queued"] == 1
    lot = create_lot(db, actor=actor, title="Surplus", reserve_cents=10_000)
    add_asset_item(db, actor=actor, lot_id=int(lot["id"]), asset_id=_asset(db, actor))
    open_lot(
        db,
        actor=actor,
        lot_id=int(lot["id"]),
        opens_on=date(2026, 12, 20),
        closes_on=date(2026, 12, 27),
    )
    result = run_disposal_reminders(db, actor=actor, as_of=AS_OF)
    assert result["queued"] == 1
    again = run_disposal_reminders(db, actor=actor, as_of=AS_OF)
    assert again["queued"] == 0
