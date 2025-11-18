"""Migrations 45-47: scaffold tags, capacity plans, disputes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v44_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 44:
            break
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

    db = Database(path)
    assert db.initialise() == MIGRATIONS[-1][0]
    with db.read() as read_conn:
        assert read_conn.execute("SELECT name FROM customers").fetchone()[0] == "Acme"
        tables = {
            row[0]
            for row in read_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {
        "scaffold_tags",
        "scaffold_tag_history",
        "capacity_plans",
        "capacity_plan_lines",
    } <= tables
    assert db.initialise() == MIGRATIONS[-1][0]


def _hire(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO hires (reference, customer_id, status, start_date, expected_end_date,"
        " created_by, created_at) VALUES ('HIRE-000001', 1, 'on_hire', '2026-12-01',"
        " '2027-02-01', 'sam', '2026-12-01T00:00:00+00:00')"
    )


def test_scaffold_tag_checks(db: Database) -> None:
    with db.transaction() as conn:
        _hire(conn)
        base = (
            "INSERT INTO scaffold_tags (reference, hire_id, label, current_kind,"
            " current_reason, issued_on, issued_by, created_at)"
            " VALUES (?, 1, ?, ?, 'reason', '2026-12-20', 'sam',"
            " '2026-12-20T00:00:00+00:00')"
        )
        conn.execute(base, ("TAG-000001", "North elevation", "green"))
        # one active tag per label per hire
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("TAG-000002", "North elevation", "amber"))
        # kind is a closed list
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("TAG-000003", "South elevation", "blue"))
        # retired needs retired_on/by together
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE scaffold_tags SET status = 'retired' WHERE reference = 'TAG-000001'"
            )


def test_capacity_plan_checks(db: Database) -> None:
    with db.transaction() as conn:
        base = (
            "INSERT INTO capacity_plans (reference, name, as_of, horizon_weeks,"
            " growth_bp, created_by, created_at) VALUES (?, 'Plan', '2026-12-20', ?, ?,"
            " 'sam', '2026-12-20T00:00:00+00:00')"
        )
        conn.execute(base, ("CAP-000001", 12, 1000))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("CAP-000002", 0, 1000))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("CAP-000003", 12, -9001))
        # applied needs applied_by/at together
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE capacity_plans SET status = 'applied' WHERE reference = 'CAP-000001'"
            )


def test_dispute_checks(db: Database, actor: str) -> None:
    from standfast.catalogue import create_customer

    customer = create_customer(db, actor=actor, name="Acme")
    with db.transaction() as conn:
        base = (
            "INSERT INTO disputes (reference, customer_id, invoice_id, hire_id,"
            " amount_cents, reason, opened_on, opened_by, created_at)"
            " VALUES (?, ?, NULL, NULL, ?, 'query', '2026-12-20', 'sam',"
            " '2026-12-20T00:00:00+00:00')"
        )
        # neither invoice nor hire: refused by CHECK
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("DSP-000001", customer["id"], 100))
