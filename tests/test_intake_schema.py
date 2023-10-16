"""Migration 29 shape: intake tables, checks and the key index."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def _batch(conn: sqlite3.Connection) -> int:
    cursor = conn.execute(
        "INSERT INTO intake_batches (reference, source_name, format, file_name,"
        " file_sha256, order_count, valid_count, invalid_count, duplicate_count,"
        " created_by, created_at) VALUES ('INB-000001', 'edi', 'json', 'o.json',"
        " 'abc', 1, 1, 0, 0, 'sam', '2026-01-01T00:00:00+00:00')"
    )
    return int(cursor.lastrowid or 0)


def _order(conn: sqlite3.Connection, batch_id: int, key: str, status: str) -> None:
    conn.execute(
        "INSERT INTO intake_orders (batch_id, row_number, idempotency_key, status,"
        " payload_json, created_at) VALUES (?, 1, ?, ?, '{}', '2026-01-01T00:00:00+00:00')",
        (batch_id, key, status),
    )


def test_intake_tables_exist(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"intake_batches", "intake_orders", "intake_order_lines"} <= tables


def test_live_idempotency_key_is_unique_but_invalid_does_not_claim(db: Database) -> None:
    with db.transaction() as conn:
        batch_id = _batch(conn)
        _order(conn, batch_id, "K1", "invalid")
        _order(conn, batch_id, "K1", "pending")  # corrected resend may claim the key
        _order(conn, batch_id, "K1", "duplicate")  # duplicates are recorded, not blocked
        with pytest.raises(sqlite3.IntegrityError):
            _order(conn, batch_id, "K1", "accepted")


def test_accepted_order_must_link_and_rejected_must_explain(db: Database) -> None:
    with db.transaction() as conn:
        batch_id = _batch(conn)
        with pytest.raises(sqlite3.IntegrityError):
            _order(conn, batch_id, "K2", "accepted")
        with pytest.raises(sqlite3.IntegrityError):
            _order(conn, batch_id, "K3", "rejected")


def test_line_quantity_and_rate_checks(db: Database) -> None:
    with db.transaction() as conn:
        batch_id = _batch(conn)
        _order(conn, batch_id, "K4", "pending")
        order_id = conn.execute("SELECT id FROM intake_orders").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO intake_order_lines (order_id, sku, quantity) VALUES (?, 'X', 0)",
                (order_id,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO intake_order_lines (order_id, sku, quantity, weekly_rate_cents)"
                " VALUES (?, 'X', 1, -5)",
                (order_id,),
            )
