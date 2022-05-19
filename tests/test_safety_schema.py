"""Migration 8: certification, training, permits, RAMS and incidents."""

from __future__ import annotations

import sqlite3

from standfast.migrations import MIGRATIONS
from standfast.store import Database, fetch_all, fetch_one


def test_migration_8_upgrades_v7_database_and_preserves_data(tmp_path) -> None:
    """A v7 yard gains the safety tables; crews and jobs survive, flags off."""
    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:7]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO crews (name, created_at) VALUES ('Alpha', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO crew_members (crew_id, name, role, created_at)"
        " VALUES (1, 'Jo Mercer', 'supervisor', '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO jobs (reference, kind, customer_id, crew_id, scheduled_date,"
        " start_time, end_time, created_by, created_at) VALUES ('JOB-000001', 'erect',"
        " 1, 1, '2026-01-05', '08:00', '12:00', 'sam', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    database = Database(path)
    assert database.initialise() == 8
    assert database.initialise() == 8
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        job = fetch_one(read_conn, "SELECT * FROM jobs")
        member = fetch_one(read_conn, "SELECT * FROM crew_members")
        types = fetch_all(read_conn, "SELECT code FROM certification_types ORDER BY code")
        requirements = fetch_one(read_conn, "SELECT COUNT(*) AS n FROM certification_requirements")
    assert {
        "certification_types",
        "certification_requirements",
        "crew_certifications",
        "training_records",
        "permits",
        "risk_assessments",
        "risk_assessment_hazards",
        "incidents",
        "corrective_actions",
    } <= tables
    assert job is not None
    # Existing jobs are grandfathered: neither start guard applies to them.
    assert job["permit_required"] == 0
    assert job["rams_required"] == 0
    assert member is not None and member["name"] == "Jo Mercer"
    # Standard types are seeded, but requirements are the yard's to define,
    # so nothing is enforced until the yard configures its matrix.
    assert [row["code"] for row in types] == [
        "ADVANCED_SCAFFOLDER",
        "DRIVING_LICENCE",
        "FIRST_AID",
        "HARNESS_INSPECTION",
        "MANUAL_HANDLING",
        "SCAFFOLDER",
        "SCAFFOLD_INSPECTOR",
        "WORKING_AT_HEIGHT",
    ]
    assert requirements is not None and requirements["n"] == 0


def test_fresh_database_reaches_schema_8(db: Database) -> None:
    assert db.initialise() == 8
    with db.read() as conn:
        row = fetch_one(conn, "SELECT COUNT(*) AS n FROM certification_types")
    assert row is not None and row["n"] == 8
