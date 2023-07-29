"""Migration 25: credit snapshots upgrade a v24 database."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all


def test_migration_25_upgrades_v24(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:24]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.commit()
    conn.close()
    database = Database(path)
    assert database.initialise() >= 25
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert "credit_score_snapshots" in tables


def test_credit_snapshot_constraints(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
        )
    bad = [
        # score without band agreement
        "INSERT INTO credit_score_snapshots (customer_id, as_of, score, band,"
        " timeliness_points, overdue_points, utilisation_points, tenure_points,"
        " volume_points, issued_invoices, settled_invoices, overdue_invoices,"
        " outstanding_cents, credit_limit_cents, recommended_limit_cents,"
        " created_by, created_at) VALUES (1, '2027-01-01', NULL, 'good',"
        " 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 'sam', 'now')",
        # points over component cap
        "INSERT INTO credit_score_snapshots (customer_id, as_of, score, band,"
        " timeliness_points, overdue_points, utilisation_points, tenure_points,"
        " volume_points, issued_invoices, settled_invoices, overdue_invoices,"
        " outstanding_cents, credit_limit_cents, recommended_limit_cents,"
        " created_by, created_at) VALUES (1, '2027-01-01', 900, 'strong',"
        " 401, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 'sam', 'now')",
    ]
    for sql in bad:
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute(sql)
