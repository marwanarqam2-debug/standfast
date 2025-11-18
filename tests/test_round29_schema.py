"""Migrations 53-55: programmes, damage waivers, load checks."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database

NOW = "2026-12-26T00:00:00+00:00"


def test_upgrade_v52_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 52:
            break
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, NOW),
        )
    conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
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
        "programmes",
        "programme_phases",
        "programme_phase_dependencies",
        "waiver_products",
        "hire_waivers",
        "waiver_claims",
        "load_checks",
    } <= tables
    assert db.initialise() == MIGRATIONS[-1][0]


def _programme(conn: sqlite3.Connection, **overrides: object) -> None:
    values: dict[str, object] = {
        "reference": "PRG-000001",
        "customer_id": 1,
        "title": "North depot rollout",
        "starts_on": "2027-01-04",
        "target_end_on": "2027-03-31",
        "created_by": "sam",
        "created_at": NOW,
    }
    values.update(overrides)
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(
        f"INSERT INTO programmes ({columns}) VALUES ({marks})",  # noqa: S608
        tuple(values.values()),
    )


def test_programme_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        _programme(conn)
        # target before start is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            _programme(conn, reference="PRG-000002", target_end_on="2027-01-01")
        # completed without a completion date is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE programmes SET status = 'completed' WHERE id = 1")
        # cancelled without a reason is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE programmes SET status = 'cancelled' WHERE id = 1")
        conn.execute(
            "INSERT INTO programme_phases (programme_id, name, planned_start_on,"
            " duration_days, planned_end_on, created_by, created_at)"
            " VALUES (1, 'Erect bay 1', '2027-01-04', 5, '2027-01-08', 'sam', ?)",
            (NOW,),
        )
        # zero duration is refused
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO programme_phases (programme_id, name, planned_start_on,"
                " duration_days, planned_end_on, created_by, created_at)"
                " VALUES (1, 'Bad', '2027-01-04', 0, '2027-01-04', 'sam', ?)",
                (NOW,),
            )
        # a phase cannot depend on itself
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO programme_phase_dependencies (phase_id, depends_on_phase_id)"
                " VALUES (1, 1)"
            )


def test_waiver_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO waiver_products (code, name, rate_bp, excess_cents,"
            " created_by, created_at) VALUES ('STD', 'Standard', 500, 10000, 'sam', ?)",
            (NOW,),
        )
        # rate above 100% is refused
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO waiver_products (code, name, rate_bp, created_by,"
                " created_at) VALUES ('BAD', 'Bad', 10001, 'sam', ?)",
                (NOW,),
            )
        # aggregate cap below per-claim cap is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO waiver_products (code, name, rate_bp, cap_cents,"
                " aggregate_cap_cents, created_by, created_at)"
                " VALUES ('BAD2', 'Bad', 100, 5000, 4000, 'sam', ?)",
                (NOW,),
            )
