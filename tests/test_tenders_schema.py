"""Migration 22: tenders upgrade a v21 database, constraints hold."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_22_upgrades_v21_and_preserves_data(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:21]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    database = Database(path)
    assert database.initialise() == MIGRATIONS[-1][0] >= 22
    assert database.initialise() >= 22
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name FROM customers")
    assert {"tenders", "tender_checklist_items"} <= tables
    assert customer is not None and customer["name"] == "Acme"


def test_tender_schema_constraints(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', 'now')")
        conn.execute(
            "INSERT INTO tenders (reference, customer_id, title, deadline_date,"
            " created_by, created_at) VALUES ('TEN-1', 1, 'Tower', '2026-05-01', 'sam', 'now')"
        )
    bad = [
        # probability above 100%
        "UPDATE tenders SET win_probability_bp = 10001 WHERE id = 1",
        # negative estimated value
        "UPDATE tenders SET estimated_value_cents = -1 WHERE id = 1",
        # submitted without a submission date
        "UPDATE tenders SET status = 'submitted' WHERE id = 1",
        # lost without a reason (and without dates)
        "UPDATE tenders SET status = 'lost', submitted_on = '2026-04-01',"
        " decided_on = '2026-04-20' WHERE id = 1",
        # decided before submitted
        "UPDATE tenders SET status = 'won', submitted_on = '2026-04-20',"
        " decided_on = '2026-04-01' WHERE id = 1",
        # checklist weight out of range
        "INSERT INTO tender_checklist_items (tender_id, criterion, weight,"
        " created_by, created_at) VALUES (1, 'margin', 11, 'sam', 'now')",
        # score without a scorer
        "INSERT INTO tender_checklist_items (tender_id, criterion, weight, score,"
        " created_by, created_at) VALUES (1, 'margin', 5, 4, 'sam', 'now')",
    ]
    for statement in bad:
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute(statement)
