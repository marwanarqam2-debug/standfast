from __future__ import annotations

import os
import stat

import pytest

from standfast.errors import DatabaseError
from standfast.store import MIGRATIONS, Database, fetch_all, fetch_one


def test_initialise_creates_private_database_and_is_idempotent(tmp_path) -> None:
    path = tmp_path / "nested" / "yard.db"
    database = Database(path)
    version = database.initialise()
    assert version == MIGRATIONS[-1][0]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert database.initialise() == version
    with database.read() as conn:
        rows = fetch_all(conn, "SELECT version FROM schema_migrations ORDER BY version")
    assert [row["version"] for row in rows] == [v for v, _ in MIGRATIONS]


def test_missing_database_is_a_typed_error(tmp_path) -> None:
    database = Database(tmp_path / "nope.db")
    with pytest.raises(DatabaseError) as raised:
        database.require_initialised()
    assert raised.value.code == "database_missing"
    assert raised.value.exit_code == 2


def test_transaction_rolls_back_on_failure(db: Database, actor: str) -> None:
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)",
            ("Acme", db.now_iso()),
        )
        raise RuntimeError("crash mid-write")
    with db.read() as conn:
        assert fetch_one(conn, "SELECT COUNT(*) AS n FROM customers") == {"n": 0}


def test_nested_transaction_joins_outer(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)", ("Outer", db.now_iso())
        )
        with db.transaction() as inner:
            assert inner is conn
            inner.execute(
                "INSERT INTO customers (name, created_at) VALUES (?, ?)",
                ("Inner", db.now_iso()),
            )
    with db.read() as conn:
        names = [r["name"] for r in fetch_all(conn, "SELECT name FROM customers ORDER BY id")]
    assert names == ["Outer", "Inner"]


def test_audit_records_actor(db: Database, actor: str) -> None:
    with db.transaction() as conn:
        db.audit(
            conn,
            actor=actor,
            action="customer.create",
            entity_type="customer",
            entity_id=1,
            detail={"name": "Acme"},
        )
    with db.read() as conn:
        row = fetch_one(conn, "SELECT actor, action, detail FROM audit_log")
    assert row is not None
    assert row["actor"] == "sam"
    assert row["action"] == "customer.create"
    assert '"Acme"' in row["detail"]


def test_migration_3_upgrades_existing_database_and_keeps_data(tmp_path) -> None:
    """A v2 yard database gains jobs/inspections tables without losing rows."""
    import sqlite3

    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:2]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES (?, ?)",
        ("Acme Builders", "2026-01-01T00:00:00+00:00"),
    )
    conn.commit()
    conn.close()

    database = Database(path)
    assert database.initialise() == 3
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name FROM customers WHERE id = 1")
    assert {
        "crews",
        "crew_members",
        "vehicles",
        "jobs",
        "inspections",
        "inspection_defects",
    } <= tables
    assert customer == {"name": "Acme Builders"}


def test_migration_3_constraints_reject_bad_rows(db: Database) -> None:
    import sqlite3

    with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO jobs (reference, kind, scheduled_date, start_time, end_time,"
            " created_by, created_at) VALUES ('JOB-X', 'erect', '2026-01-05',"
            " '12:00', '12:00', 'sam', ?)",
            (db.now_iso(),),
        )
