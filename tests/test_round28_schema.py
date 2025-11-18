"""Migrations 51-52: quality audits and customer onboarding."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database

NOW = "2026-12-26T00:00:00+00:00"


def test_upgrade_v50_to_current_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > 50:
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
        "quality_audits",
        "quality_audit_findings",
        "quality_corrective_actions",
    } <= tables
    assert db.initialise() == MIGRATIONS[-1][0]


def _audit(conn: sqlite3.Connection, **overrides: object) -> None:
    values: dict[str, object] = {
        "reference": "QA-000001",
        "title": "Yard housekeeping",
        "scope_kind": "process",
        "process_name": "goods-in",
        "auditor": "sam",
        "scheduled_on": "2026-12-28",
        "due_on": "2026-12-30",
        "created_by": "jo",
        "created_at": NOW,
    }
    values.update(overrides)
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(
        f"INSERT INTO quality_audits ({columns}) VALUES ({marks})",  # noqa: S608
        tuple(values.values()),
    )


def test_quality_audit_checks(db: Database) -> None:
    with db.transaction() as conn:
        _audit(conn)
        # scope link must match the scope kind exactly
        with pytest.raises(sqlite3.IntegrityError):
            _audit(conn, reference="QA-000002", scope_kind="yard")
        with pytest.raises(sqlite3.IntegrityError):
            _audit(conn, reference="QA-000003", yard_id=1)
        # due before scheduled is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            _audit(conn, reference="QA-000004", due_on="2026-12-27")
        # closure is segregated from completion in the schema too
        with pytest.raises(sqlite3.IntegrityError):
            _audit(
                conn,
                reference="QA-000005",
                status="closed",
                started_on="2026-12-28",
                started_by="sam",
                completed_on="2026-12-29",
                completed_by="sam",
                closed_on="2026-12-30",
                closed_by="sam",
            )


def test_finding_and_action_checks(db: Database) -> None:
    with db.transaction() as conn:
        _audit(conn)
        conn.execute(
            "INSERT INTO quality_audit_findings (reference, audit_id, category,"
            " severity, description, raised_by, raised_at) VALUES"
            " ('QF-000001', 1, 'storage', 'major', 'tubes on walkway', 'sam', ?)",
            (NOW,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO quality_audit_findings (reference, audit_id, category,"
                " severity, description, raised_by, raised_at) VALUES"
                " ('QF-000002', 1, 'storage', 'huge', 'x', 'sam', ?)",
                (NOW,),
            )
        # a closed finding needs evidence, not just a status flip
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE quality_audit_findings SET status = 'closed' WHERE id = 1")
        conn.execute(
            "INSERT INTO quality_corrective_actions (finding_id, description,"
            " owner, due_on, created_by, created_at) VALUES"
            " (1, 'clear walkway', 'jo', '2027-01-05', 'sam', ?)",
            (NOW,),
        )
        # verification by the completer is refused by the schema
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE quality_corrective_actions SET status = 'verified',"
                " completed_by = 'jo', completed_on = '2027-01-03',"
                " completion_note = 'done', verified_by = 'jo',"
                " verified_on = '2027-01-04', verification_note = 'seen'"
                " WHERE id = 1"
            )


def test_onboarding_checks(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO onboarding_cases (reference, company_name, opened_by,"
            " opened_on, created_at) VALUES ('OB-000001', 'Acme', 'jo',"
            " '2026-12-26', ?)",
            (NOW,),
        )
        # approval by the opener is refused by the schema
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE onboarding_cases SET status = 'approved',"
                " approved_by = 'jo', approved_on = '2026-12-27' WHERE id = 1"
            )
        # activation without a customer is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE onboarding_cases SET status = 'activated',"
                " approved_by = 'sam', approved_on = '2026-12-27',"
                " activated_by = 'sam', activated_on = '2026-12-28' WHERE id = 1"
            )
        # a waived check must cite its evidence
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO onboarding_checks (case_id, check_kind, outcome,"
                " detail, checked_by, checked_on, created_at) VALUES"
                " (1, 'credit_check', 'waived', 'known payer', 'sam',"
                " '2026-12-27', ?)",
                (NOW,),
            )
