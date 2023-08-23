"""Migration 26 shape: tables, checks, availability view column."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def test_hp_tables_and_view_column(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        columns = [row[1] for row in conn.execute("PRAGMA table_info(component_availability)")]
    assert {"hp_agreements", "hp_lines", "hp_schedule", "hp_payments"} <= tables
    assert "hp_committed" in columns


def test_hp_schema_checks_refuse_incoherent_rows(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO hp_agreements (reference, customer_id, start_on,"
                " term_months, deposit_cents, cash_price_cents, financed_cents,"
                " created_by, created_at) VALUES ('HP-1', 1, '2026-01-01', 12,"
                " 100, 1000, 999, 'sam', '2026-01-01T00:00:00+00:00')"
            )
