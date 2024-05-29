"""Migration 35 shape: journal tables and their CHECKs."""

from __future__ import annotations

import sqlite3

import pytest

from standfast.store import Database


def test_migration_35_tables_exist(db: Database) -> None:
    with db.read() as conn:
        names = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"chart_of_accounts", "journal_periods", "journal_entries", "journal_lines"} <= names


def test_journal_line_must_be_one_sided(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO chart_of_accounts (code, name, account_type,"
            " normal_balance, created_by, created_at)"
            " VALUES ('1000', 'Cash', 'asset', 'debit', 'sam', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO journal_entries (reference, entry_date, source_type, source_id,"
            " source_key, memo, total_cents, created_by, created_at)"
            " VALUES ('JRN-1', '2026-01-01', 'manual', NULL, 'manual:1', 'x', 100,"
            " 'sam', '2026-01-01')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO journal_lines (entry_id, account_id, debit_cents,"
                " credit_cents) VALUES (1, 1, 100, 100)"
            )


def test_journal_source_key_unique(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO journal_entries (reference, entry_date, source_type, source_id,"
            " source_key, memo, total_cents, created_by, created_at)"
            " VALUES ('JRN-1', '2026-01-01', 'invoice', 1, 'invoice:1', 'x', 100,"
            " 'sam', '2026-01-01')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO journal_entries (reference, entry_date, source_type, source_id,"
                " source_key, memo, total_cents, created_by, created_at)"
                " VALUES ('JRN-2', '2026-01-01', 'invoice', 1, 'invoice:1', 'y',"
                " 100, 'sam', '2026-01-01')"
            )
