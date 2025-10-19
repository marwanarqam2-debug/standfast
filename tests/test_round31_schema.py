"""Migrations 57-59: approvals, data quality, rostering."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from standfast.migrations import MIGRATIONS
from standfast.store import Database

NOW = "2026-12-27T00:00:00+00:00"


def _upgrade(tmp_path: Path, upto: int) -> Database:
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS:
        if version > upto:
            break
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, NOW),
        )
    conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
    conn.commit()
    conn.close()
    return Database(path)


def _tables(db: Database) -> set[str]:
    with db.read() as conn:
        return {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }


def test_upgrade_v56_to_current_keeps_data(tmp_path: Path) -> None:
    db = _upgrade(tmp_path, 56)
    assert db.initialise() == MIGRATIONS[-1][0]
    with db.read() as conn:
        assert conn.execute("SELECT name FROM customers").fetchone()[0] == "Acme"
    assert {
        "approval_chains",
        "approval_steps",
        "approval_delegations",
    } <= _tables(db)
    assert db.initialise() == MIGRATIONS[-1][0]


def _chain(conn: sqlite3.Connection, **overrides: object) -> None:
    values: dict[str, object] = {
        "reference": "APR-000001",
        "subject_kind": "credit_limit",
        "subject_id": 1,
        "subject_reference": "Acme",
        "title": "Raise credit limit",
        "amount_cents": 500_000,
        "requested_by": "sam",
        "requested_on": "2026-12-27",
        "expires_on": "2027-01-10",
        "created_at": NOW,
    }
    values.update(overrides)
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(
        f"INSERT INTO approval_chains ({columns}) VALUES ({marks})",  # noqa: S608
        tuple(values.values()),
    )


def test_approval_chain_checks(db: Database) -> None:
    with db.transaction() as conn:
        _chain(conn)
        # a second pending chain for the same subject is refused
        with pytest.raises(sqlite3.IntegrityError):
            _chain(conn, reference="APR-000002")
        # a discount chain without basis points is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            _chain(
                conn,
                reference="APR-000003",
                subject_kind="price_discount",
                subject_id=2,
                amount_cents=None,
            )
        # expiry before the request is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            _chain(
                conn,
                reference="APR-000004",
                subject_id=3,
                expires_on="2026-12-01",
            )
        # cancelled without a reason is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE approval_chains SET status = 'cancelled' WHERE id = 1")


def test_approval_step_and_delegation_checks(db: Database) -> None:
    with db.transaction() as conn:
        _chain(conn)
        # a step needs exactly one of role / named approver
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO approval_steps (chain_id, step_number, created_at) VALUES (1, 1, ?)",
                (NOW,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO approval_steps (chain_id, step_number, required_role,"
                " named_approver, created_at) VALUES (1, 1, 'manager', 'jo', ?)",
                (NOW,),
            )
        conn.execute(
            "INSERT INTO approval_steps (chain_id, step_number, required_role, created_at)"
            " VALUES (1, 1, 'manager', ?)",
            (NOW,),
        )
        # decided without a decider is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE approval_steps SET status = 'approved' WHERE id = 1")
        # delegation to oneself is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO approval_delegations (delegator, delegate, starts_on,"
                " ends_on, reason, created_by, created_at)"
                " VALUES ('jo', 'jo', '2026-12-27', '2027-01-03', 'leave', 'jo', ?)",
                (NOW,),
            )


def test_data_quality_tables_and_checks(db: Database) -> None:
    assert {
        "data_quality_rules",
        "data_quality_runs",
        "data_quality_violations",
    } <= _tables(db)
    with db.transaction() as conn:
        # a stale-draft rule without a threshold is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO data_quality_rules (reference, code, name, check_kind,"
                " created_by, created_at) VALUES ('DQR-000001', 'stale', 'Stale',"
                " 'stale_draft_hire', 'sam', ?)",
                (NOW,),
            )
        conn.execute(
            "INSERT INTO data_quality_rules (reference, code, name, check_kind,"
            " threshold_days, created_by, created_at) VALUES ('DQR-000001', 'stale',"
            " 'Stale', 'stale_draft_hire', 30, 'sam', ?)",
            (NOW,),
        )
        # rule codes are unique
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO data_quality_rules (reference, code, name, check_kind,"
                " created_by, created_at) VALUES ('DQR-000002', 'stale', 'Again',"
                " 'customer_missing_email', 'sam', ?)",
                (NOW,),
            )


def test_roster_tables_and_checks(db: Database) -> None:
    assert {"roster_periods", "shift_patterns", "roster_assignments"} <= _tables(db)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO roster_periods (reference, name, starts_on, ends_on,"
            " created_by, created_at) VALUES ('ROS-000001', 'Week 1',"
            " '2027-01-04', '2027-01-10', 'sam', ?)",
            (NOW,),
        )
        # publishing by the creator is incoherent in the schema
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE roster_periods SET status = 'published',"
                " published_by = 'sam', published_on = '2027-01-03' WHERE id = 1"
            )
        # a shift ending before it starts is incoherent
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO shift_patterns (code, name, start_time, end_time,"
                " created_by, created_at) VALUES ('NIGHT', 'Night', '22:00',"
                " '06:00', 'sam', ?)",
                (NOW,),
            )
        # a rest assignment carrying a pattern is incoherent
        conn.execute("INSERT INTO crews (name, created_at) VALUES ('Crew A', ?)", (NOW,))
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, created_at) VALUES (1, 'Jo', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO shift_patterns (code, name, start_time, end_time,"
            " created_by, created_at) VALUES ('DAY', 'Day', '07:00', '17:00',"
            " 'sam', ?)",
            (NOW,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO roster_assignments (period_id, member_id, pattern_id,"
                " work_date, kind, created_by, created_at)"
                " VALUES (1, 1, 1, '2027-01-04', 'rest', 'sam', ?)",
                (NOW,),
            )
