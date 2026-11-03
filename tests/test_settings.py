"""Typed settings: defaults, overrides, validation, audit."""

from __future__ import annotations

import pytest

from standfast.analytics.core import audit_trail
from standfast.errors import DatabaseError, NotFoundError, ValidationError
from standfast.settings import (
    company_profile,
    get_setting,
    list_settings,
    parse_setting_input,
    set_setting,
    setting_value,
)
from standfast.store import Database


def test_defaults_without_overrides(db: Database) -> None:
    rows = list_settings(db)
    assert len(rows) == 36
    assert all(row["source"] == "default" for row in rows)
    assert setting_value(db, "defaults.tax_rate_basis_points") == 0
    assert setting_value(db, "defaults.transport_base_cents") == 5000
    assert company_profile(db)["name"] == "Standfast"


def test_set_and_read_back_with_audit(db: Database, actor: str) -> None:
    row = set_setting(db, actor=actor, key="company.name", value="  Acme Scaffold Ltd ")
    assert row["value"] == "Acme Scaffold Ltd"
    assert row["source"] == "stored"
    assert row["updated_by"] == actor
    set_setting(db, actor=actor, key="defaults.tax_rate_basis_points", value=2000)
    assert setting_value(db, "defaults.tax_rate_basis_points") == 2000
    entries = audit_trail(db, entity_type="setting")
    assert entries[0]["detail"]["key"] == "defaults.tax_rate_basis_points"
    assert entries[0]["detail"]["old_value"] == 0
    assert entries[0]["detail"]["new_value"] == 2000


def test_unknown_key_and_invalid_values(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        get_setting(db, "company.nope")
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="defaults.tax_rate_basis_points", value=10_001)
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="defaults.payment_terms_days", value=-1)
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="company.email", value="not-an-email")
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="company.name", value="   ")
    with pytest.raises(ValidationError):
        set_setting(db, actor="", key="company.name", value="Acme")
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="defaults.transport_base_cents", value=True)


def test_parse_input_money_and_int(db: Database, actor: str) -> None:
    assert parse_setting_input("defaults.transport_base_cents", "62.50") == 6250
    assert parse_setting_input("defaults.payment_terms_days", "14") == 14
    with pytest.raises(ValidationError):
        parse_setting_input("defaults.payment_terms_days", "fortnight")
    set_setting(db, actor=actor, key="company.currency_code", value="gbp")
    assert setting_value(db, "company.currency_code") == "GBP"


def test_corrupt_stored_value_fails_loudly(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO settings (key, value, updated_by, updated_at)"
            " VALUES ('defaults.tax_rate_basis_points', 'banana', 'sam', '2026-01-01')"
        )
    with pytest.raises(DatabaseError):
        get_setting(db, "defaults.tax_rate_basis_points")
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO settings (key, value, updated_by, updated_at)"
            " VALUES ('mystery.key', 'x', 'sam', '2026-01-01')"
        )
    with pytest.raises(DatabaseError):
        list_settings(db)


def test_labour_limits_settings_drive_timesheets(db: Database) -> None:
    from datetime import date

    import pytest

    from standfast.errors import ValidationError
    from standfast.settings import get_setting, set_setting
    from standfast.timesheets import add_entry, create_timesheet
    from standfast.workforce import add_crew_member, create_crew

    assert get_setting(db, "labour.overtime_threshold_minutes")["value"] == 480
    with pytest.raises(ValidationError):
        set_setting(db, actor="sam", key="labour.overtime_threshold_minutes", value=30)
    set_setting(db, actor="sam", key="labour.overtime_threshold_minutes", value=420)
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2400
    )
    sheet = create_timesheet(
        db,
        actor="sam",
        member_id=int(crew["members"][0]["id"]),
        week_start=date(2026, 12, 21),
    )
    sheet = add_entry(
        db,
        actor="sam",
        timesheet_id=int(sheet["id"]),
        entry_date=date(2026, 12, 21),
        minutes=480,
    )
    assert sheet["minutes_by_kind"] == {"standard": 420, "overtime": 60}


def test_round31_setting_bounds(db: Database, actor: str) -> None:
    import pytest

    from standfast.errors import ValidationError
    from standfast.settings import get_setting, set_setting

    assert get_setting(db, "approvals.po_threshold_cents")["value"] == 0
    assert get_setting(db, "roster.max_consecutive_days")["value"] == 6
    assert get_setting(db, "roster.min_rest_days_per_week")["value"] == 1
    set_setting(db, actor=actor, key="roster.max_consecutive_days", value=14)
    assert get_setting(db, "roster.max_consecutive_days")["value"] == 14
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="roster.max_consecutive_days", value=15)
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="roster.min_rest_days_per_week", value=4)
    with pytest.raises(ValidationError):
        set_setting(db, actor=actor, key="approvals.po_threshold_cents", value=-1)
