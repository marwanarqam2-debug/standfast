"""Migrations 42-44: optimisation, checklists, portal packs."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database


def test_upgrade_v41_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 41:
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
        "optimisation_runs",
        "optimisation_lines",
        "checklist_templates",
        "checklist_items",
        "checklist_inspections",
        "checklist_results",
        "portal_packs",
        "portal_pack_generations",
    } <= tables
    assert db.initialise() == MIGRATIONS[-1][0]


def test_optimisation_checks(db: Database) -> None:
    with db.transaction() as conn:
        base = (
            "INSERT INTO optimisation_runs (reference, as_of, service_level_bp,"
            " review_days, history_weeks, default_lead_days, created_by, created_at)"
            " VALUES (?, '2026-03-02', ?, 7, 26, 14, 'sam', '2026-12-26T00:00:00+00:00')"
        )
        conn.execute(base, ("OPT-000001", 9500))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("OPT-000002", 4999))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("OPT-000003", 10000))
        # applied status without applied_by/at refused
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE optimisation_runs SET status = 'applied' WHERE reference = 'OPT-000001'"
            )


def test_checklist_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO checklist_templates (code, name, created_by, created_at)"
            " VALUES ('T1', 'Template', 'sam', '2026-12-26T00:00:00+00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO checklist_templates (code, name, created_by, created_at)"
                " VALUES ('T1', 'Duplicate', 'sam', '2026-12-26T00:00:00+00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO checklist_items (template_id, sequence, prompt, severity)"
                " VALUES (1, 1, 'Check', 'fatal')"
            )


def test_portal_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
        )
        base = (
            "INSERT INTO portal_packs (reference, customer_id, name, sections,"
            " cadence, next_due_on, created_by, created_at)"
            " VALUES (?, 1, ?, 'hires', ?, '2027-01-01', 'sam',"
            " '2026-12-26T00:00:00+00:00')"
        )
        conn.execute(base, ("PPACK-000001", "Monthly", "monthly"))
        # name unique per customer
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("PPACK-000002", "Monthly", "weekly"))
        # cadence is a closed list
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base, ("PPACK-000003", "Daily", "daily"))
