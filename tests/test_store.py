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
