"""Migration 32: webhook outbox schema constraints."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database

SUB = (
    "INSERT INTO webhook_subscriptions (name, url, event_types_json, secret_ref,"
    " created_by, created_at, updated_by, updated_at)"
    " VALUES (?, ?, ?, ?, 'sam', '2026-01-01', 'sam', '2026-01-01')"
)


def _subscription(db: Database, name: str = "ops") -> int:
    with db.transaction() as conn:
        cursor = conn.execute(
            SUB, (name, "https://example.invalid/hook", '["hire.created"]', "HOOK_SECRET")
        )
        return int(cursor.lastrowid or 0)


def test_webhook_tables_exist(db: Database) -> None:
    with db.read() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"webhook_subscriptions", "webhook_events", "webhook_attempts"} <= tables


def test_subscription_name_unique_and_status_checked(db: Database) -> None:
    _subscription(db)
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(SUB, ("ops", "https://example.invalid/x", "[]", "HOOK_SECRET"))
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute("UPDATE webhook_subscriptions SET status = 'gone' WHERE name = 'ops'")


def test_max_attempts_bounded(db: Database) -> None:
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO webhook_subscriptions (name, url, event_types_json, secret_ref,"
            " max_attempts, created_by, created_at, updated_by, updated_at)"
            " VALUES ('x', 'https://example.invalid', '[]', 'S', 0,"
            " 'sam', '2026-01-01', 'sam', '2026-01-01')"
        )


def test_event_audit_once_and_delivered_coherence(db: Database) -> None:
    subscription_id = _subscription(db)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO audit_log (actor, action, entity_type, entity_id, detail, created_at)"
            " VALUES ('sam', 'hire.create', 'hire', 1, '{}', '2026-01-01')"
        )
        audit_id = int(conn.execute("SELECT MAX(id) FROM audit_log").fetchone()[0])
        event = (
            "INSERT INTO webhook_events (subscription_id, audit_id, event_type, entity_type,"
            " entity_id, payload_json, next_attempt_at, created_at)"
            " VALUES (?, ?, 'hire.created', 'hire', 1, '{}', '2026-01-01', '2026-01-01')"
        )
        conn.execute(event, (subscription_id, audit_id))
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(event, (subscription_id, audit_id))
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(
            "UPDATE webhook_events SET status = 'delivered' WHERE subscription_id = ?",
            (subscription_id,),
        )


def test_attempt_number_unique_per_event(db: Database) -> None:
    subscription_id = _subscription(db)
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO webhook_events (subscription_id, event_type, entity_type,"
            " payload_json, next_attempt_at, created_at)"
            " VALUES (?, 'webhook.test', 'webhook_subscription', '{}',"
            " '2026-01-01', '2026-01-01')",
            (subscription_id,),
        )
        event_id = int(cursor.lastrowid or 0)
        attempt = (
            "INSERT INTO webhook_attempts (event_id, attempt_number, attempted_at, outcome)"
            " VALUES (?, 1, '2026-01-01', 'failed')"
        )
        conn.execute(attempt, (event_id,))
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute(attempt, (event_id,))
