"""Migration 17: insurance tables, constraints, upgrade path."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_insurance_schema_exists(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"insurance_policies", "insurance_claims"} <= tables
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        assert version == MIGRATIONS[-1][0] >= 17


def _policy(conn: sqlite3.Connection) -> int:
    cursor = conn.execute(
        "INSERT INTO insurance_policies (reference, kind, insurer, policy_number,"
        " cover_limit_cents, excess_cents, premium_cents, valid_from, valid_to,"
        " created_by, created_at) VALUES ('POL-1', 'plant', 'Acme Mutual', 'PN-1',"
        " 1000000, 50000, 120000, '2026-01-01', '2026-12-31', 'sam', 'now')"
    )
    return int(cursor.lastrowid or 0)


def test_policy_constraints(db: Database) -> None:
    with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO insurance_policies (reference, kind, insurer, policy_number,"
            " cover_limit_cents, valid_from, valid_to, created_by, created_at)"
            " VALUES ('POL-X', 'life', 'A', 'P', 100, '2026-01-01', '2026-12-31',"
            " 'sam', 'now')"
        )
    with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
        # Excess must stay below the cover limit.
        conn.execute(
            "INSERT INTO insurance_policies (reference, kind, insurer, policy_number,"
            " cover_limit_cents, excess_cents, valid_from, valid_to, created_by,"
            " created_at) VALUES ('POL-Y', 'plant', 'A', 'P', 100, 100,"
            " '2026-01-01', '2026-12-31', 'sam', 'now')"
        )


def test_claim_money_constraints(db: Database) -> None:
    with db.transaction() as conn:
        policy_id = _policy(conn)
        with pytest.raises(sqlite3.IntegrityError):
            # Settled plus excess cannot exceed the amount claimed.
            conn.execute(
                "INSERT INTO insurance_claims (reference, policy_id, occurred_on,"
                " notified_on, description, amount_claimed_cents,"
                " excess_applied_cents, amount_settled_cents, status, settled_on,"
                " created_by, created_at) VALUES ('CLM-1', ?, '2026-02-01',"
                " '2026-02-03', 'damage', 100000, 50000, 60000, 'settled',"
                " '2026-03-01', 'sam', 'now')",
                (policy_id,),
            )


def test_upgrade_preserves_data(tmp_path) -> None:  # type: ignore[no-untyped-def]
    database = Database(tmp_path / "old.db")
    database.initialise()
    with database.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01')")
    assert database.initialise() == MIGRATIONS[-1][0]
    with database.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1
