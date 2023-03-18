"""Migration 18: subcontractor tables and constraints."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_subcontractor_schema_exists(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "subcontractors",
            "subcontractor_work_orders",
            "subcontractor_invoices",
        } <= tables
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        assert version == MIGRATIONS[-1][0] >= 18


def test_work_order_needs_job_or_hire(db: Database) -> None:
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO subcontractors (reference, name, trade, created_by, created_at)"
            " VALUES ('SUB-1', 'Acme Scaffolds', 'erect', 'sam', 'now')"
        )
        sub_id = int(cursor.lastrowid or 0)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO subcontractor_work_orders (reference, subcontractor_id,"
                " description, agreed_price_cents, scheduled_date, issued_by, issued_at)"
                " VALUES ('SWO-1', ?, 'erect', 1000, '2026-02-01', 'sam', 'now')",
                (sub_id,),
            )
