"""Migration 27 shape and environment settings defaults."""

from __future__ import annotations

from standfast.settings import setting_value
from standfast.store import Database


def test_waste_tables_exist(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"waste_streams", "waste_consignments"} <= tables


def test_environment_setting_defaults(db: Database) -> None:
    assert setting_value(db, "environment.diesel_co2_grams_per_litre") == 2680
    assert setting_value(db, "environment.gate_overstay_hours") == 12
