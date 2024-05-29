"""Migration 34: compliance table, designs rebuild, upgrade path."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_compliance_table_and_design_kinds(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO compliance_obligations (reference, kind, title, owner,"
            " due_on, created_by, created_at) VALUES ('CMP-000001', 'insurance',"
            " 'Renew plant cover', 'ops', '2027-01-01', 'sam', '2026-12-25')"
        )
        for kind in ("temporary_roof", "propping"):
            conn.execute(
                "INSERT INTO designs (reference, name, kind, spec_json, result_json,"
                " created_by, created_at) VALUES (?, 'D', ?, '{}', '{}', 'sam',"
                " '2026-12-25')",
                (f"DSN-{kind}", kind),
            )
    with db.read() as conn:
        assert fetch_one(conn, "SELECT COUNT(*) AS n FROM compliance_obligations") == {"n": 1}
        kinds = [row["kind"] for row in fetch_all(conn, "SELECT kind FROM designs ORDER BY id")]
    assert kinds == ["temporary_roof", "propping"]


def test_compliance_constraints_reject_bad_rows(db: Database) -> None:
    inserts = [
        # unknown kind
        "INSERT INTO compliance_obligations (reference, kind, title, owner,"
        " due_on, created_by, created_at) VALUES ('CMP-1', 'tax', 'T', 'ops',"
        " '2027-01-01', 'sam', '2026-12-25')",
        # derived without source_key
        "INSERT INTO compliance_obligations (reference, kind, title, owner,"
        " due_on, created_by, created_at, source_type)"
        " VALUES ('CMP-2', 'insurance', 'T', 'ops', '2027-01-01', 'sam',"
        " '2026-12-25', 'derived')",
        # non-positive recurrence
        "INSERT INTO compliance_obligations (reference, kind, title, owner,"
        " due_on, recurrence_months, created_by, created_at)"
        " VALUES ('CMP-3', 'insurance', 'T', 'ops', '2027-01-01', 0, 'sam',"
        " '2026-12-25')",
    ]
    for sql in inserts:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)


def test_migration_34_upgrades_v33_database_keeping_designs(tmp_path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 33:
            break
        for statement in script.split(";"):
            if statement.strip():
                conn.execute(statement)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-25')", (version,))
    conn.execute(
        "INSERT INTO designs (reference, name, kind, spec_json, result_json,"
        " created_by, created_at) VALUES ('DSN-000001', 'Old', 'birdcage', '{}',"
        " '{}', 'sam', '2026-12-25')"
    )
    conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-12-25')")
    conn.commit()
    conn.close()
    database = Database(path)
    assert database.initialise() == MIGRATIONS[-1][0]
    with database.read() as read_conn:
        rows = fetch_all(read_conn, "SELECT reference, kind FROM designs")
        assert rows == [{"reference": "DSN-000001", "kind": "birdcage"}]
        assert fetch_one(read_conn, "SELECT COUNT(*) AS n FROM compliance_obligations") == {"n": 0}
        assert read_conn.execute("PRAGMA foreign_key_check").fetchall() == []
