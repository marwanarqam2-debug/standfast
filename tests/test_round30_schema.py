"""Migration 56: incident investigations, evidence, recommendations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database

NOW = "2026-12-27T00:00:00+00:00"


def test_upgrade_v55_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 55:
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
        "incident_investigations",
        "investigation_evidence",
        "investigation_recommendations",
    } <= tables
    assert db.initialise() == MIGRATIONS[-1][0]


def _incident(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO incidents (reference, occurred_on, reported_on, reported_by,"
        " severity, description, created_by, created_at)"
        " VALUES ('INC-000001', '2026-12-20', '2026-12-20', 'sam', 'moderate',"
        " 'Board slipped', 'sam', ?)",
        (NOW,),
    )


def _investigation(conn: sqlite3.Connection, **overrides: object) -> None:
    values: dict[str, object] = {
        "reference": "INVG-000001",
        "incident_id": 1,
        "title": "Board slip investigation",
        "lead_investigator": "lee",
        "opened_by": "sam",
        "opened_on": "2026-12-21",
        "due_on": "2027-01-04",
        "created_at": NOW,
    }
    values.update(overrides)
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(
        f"INSERT INTO incident_investigations ({columns}) VALUES ({marks})",  # noqa: S608
        tuple(values.values()),
    )


def test_investigation_checks(db: Database) -> None:
    with db.transaction() as conn:
        _incident(conn)
        _investigation(conn)
        # a second live investigation for the same incident is refused
        with pytest.raises(sqlite3.IntegrityError):
            _investigation(conn, reference="INVG-000002")
        # concluded without root cause/findings is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE incident_investigations SET status = 'concluded' WHERE id = 1")
        # due before opened is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            _investigation(
                conn,
                reference="INVG-000003",
                incident_id=1,
                status="cancelled",
                cancel_reason="duplicate",
                cancelled_by="sam",
                cancelled_on="2026-12-22",
                due_on="2026-12-01",
            )


def test_signoff_segregation_in_schema(db: Database) -> None:
    with db.transaction() as conn:
        _incident(conn)
        _investigation(
            conn,
            status="concluded",
            root_cause_category="procedure",
            root_cause_detail="Boards not secured",
            findings_summary="Toe boards missing",
            concluded_by="lee",
            concluded_on="2026-12-28",
        )
        # lead investigator cannot sign off their own investigation
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE incident_investigations SET status = 'signed_off',"
                " signed_off_by = 'lee', signed_off_on = '2026-12-29' WHERE id = 1"
            )
        conn.execute(
            "UPDATE incident_investigations SET status = 'signed_off',"
            " signed_off_by = 'pat', signed_off_on = '2026-12-29' WHERE id = 1"
        )


def test_recommendation_checks(db: Database) -> None:
    with db.transaction() as conn:
        _incident(conn)
        _investigation(conn)
        # actioned without a corrective action link is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO investigation_recommendations (investigation_id,"
                " description, owner, due_on, status, created_by, created_at)"
                " VALUES (1, 'Retrain crew', 'lee', '2027-01-10', 'actioned',"
                " 'sam', ?)",
                (NOW,),
            )
        # rejected without a reason is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO investigation_recommendations (investigation_id,"
                " description, owner, due_on, status, created_by, created_at)"
                " VALUES (1, 'Retrain crew', 'lee', '2027-01-10', 'rejected',"
                " 'sam', ?)",
                (NOW,),
            )
