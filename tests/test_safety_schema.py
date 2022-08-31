"""Migration 8: certification, training, permits, RAMS and incidents."""

from __future__ import annotations

import sqlite3

import pytest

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
    assert database.initialise() == 10
    assert database.initialise() == 10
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


def test_fresh_database_reaches_latest_schema(db: Database) -> None:
    assert db.initialise() == 10
    with db.read() as conn:
        row = fetch_one(conn, "SELECT COUNT(*) AS n FROM certification_types")
    assert row is not None and row["n"] == 8


def _seed_parents(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (db.now_iso(),))
        conn.execute(
            "INSERT INTO sites (customer_id, name, created_at) VALUES (1, 'Depot', ?)",
            (db.now_iso(),),
        )
        conn.execute("INSERT INTO crews (name, created_at) VALUES ('Alpha', ?)", (db.now_iso(),))
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, role, created_at)"
            " VALUES (1, 'Jo Mercer', 'supervisor', ?)",
            (db.now_iso(),),
        )


def test_migration_8_constraints_reject_bad_rows(db: Database) -> None:
    _seed_parents(db)
    bad_statements = [
        # Certification type codes are unique; validity is positive or null.
        "INSERT INTO certification_types (code, name, created_at)"
        " VALUES ('SCAFFOLDER', 'Duplicate', '2026-01-01')",
        "INSERT INTO certification_types (code, name, validity_months, created_at)"
        " VALUES ('X1', 'Bad', 0, '2026-01-01')",
        # A requirement must name a job kind, a role, or both -- and be unique.
        "INSERT INTO certification_requirements (certification_type_id, created_by,"
        " created_at) VALUES (1, 'sam', '2026-01-01')",
        "INSERT INTO certification_requirements (certification_type_id, job_kind, role,"
        " created_by, created_at) VALUES (1, 'fly', 'scaffolder', 'sam', '2026-01-01')",
        # A card cannot expire or be revoked before it was issued, and a
        # revocation needs its reason.
        "INSERT INTO crew_certifications (member_id, certification_type_id, issued_on,"
        " expires_on, created_by, created_at)"
        " VALUES (1, 1, '2026-02-01', '2026-01-01', 'sam', '2026-01-01')",
        "INSERT INTO crew_certifications (member_id, certification_type_id, issued_on,"
        " revoked_on, created_by, created_at)"
        " VALUES (1, 1, '2026-01-01', '2026-02-01', 'sam', '2026-01-01')",
        # Training cannot expire before it was completed.
        "INSERT INTO training_records (member_id, title, completed_on, expires_on,"
        " created_by, created_at) VALUES (1, 'Course', '2026-02-01', '2026-01-01',"
        " 'sam', '2026-01-01')",
        # A permit must attach to something; approval and cancellation
        # carry their evidence.
        "INSERT INTO permits (reference, kind, issued_on, created_by, created_at)"
        " VALUES ('PERMIT-X1', 'hot_work', '2026-01-01', 'sam', '2026-01-01')",
        "INSERT INTO permits (reference, kind, site_id, issued_on, status, created_by,"
        " created_at) VALUES ('PERMIT-X2', 'hot_work', 1, '2026-01-01', 'approved',"
        " 'sam', '2026-01-01')",
        "INSERT INTO permits (reference, kind, site_id, issued_on, status, created_by,"
        " created_at) VALUES ('PERMIT-X3', 'hot_work', 1, '2026-01-01', 'cancelled',"
        " 'sam', '2026-01-01')",
        # RAMS approval is segregated from the assessor even in SQL.
        "INSERT INTO risk_assessments (reference, title, assessor, assessed_on, status,"
        " approved_by, approved_on, created_by, created_at) VALUES ('RAMS-X1', 'T',"
        " 'sam', '2026-01-01', 'approved', 'sam', '2026-01-02', 'sam', '2026-01-01')",
        "INSERT INTO risk_assessments (reference, title, assessor, assessed_on, status,"
        " created_by, created_at) VALUES ('RAMS-X2', 'T', 'sam', '2026-01-01',"
        " 'superseded', 'sam', '2026-01-01')",
        # Incident coherence: near misses injure nobody, lost days need
        # lost time, closure needs a root cause.
        "INSERT INTO incidents (reference, occurred_on, reported_on, reported_by, severity,"
        " description, injured_name, created_by, created_at) VALUES ('INC-X1',"
        " '2026-01-01', '2026-01-01', 'sam', 'near_miss', 'Dropped coupler', 'Jo',"
        " 'sam', '2026-01-01')",
        "INSERT INTO incidents (reference, occurred_on, reported_on, reported_by, severity,"
        " description, lost_days, created_by, created_at) VALUES ('INC-X2',"
        " '2026-01-01', '2026-01-01', 'sam', 'minor', 'Cut hand', 2, 'sam', '2026-01-01')",
        "INSERT INTO incidents (reference, occurred_on, reported_on, reported_by, severity,"
        " description, status, closed_on, created_by, created_at) VALUES ('INC-X3',"
        " '2026-01-01', '2026-01-01', 'sam', 'minor', 'Cut hand', 'closed',"
        " '2026-01-03', 'sam', '2026-01-01')",
        "INSERT INTO incidents (reference, occurred_on, reported_on, reported_by, severity,"
        " description, created_by, created_at) VALUES ('INC-X4', '2026-01-02',"
        " '2026-01-01', 'sam', 'minor', 'Reported before it happened', 'sam', '2026-01-01')",
    ]
    with db.transaction() as conn:
        # One good requirement, so the duplicate below has something to hit.
        conn.execute(
            "INSERT INTO certification_requirements (certification_type_id, job_kind, role,"
            " created_by, created_at) VALUES (1, 'erect', 'scaffolder', 'sam', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO risk_assessments (reference, title, assessor, assessed_on,"
            " created_by, created_at) VALUES ('RAMS-000001', 'Erect', 'sam',"
            " '2026-01-01', 'sam', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO incidents (reference, occurred_on, reported_on, reported_by,"
            " severity, description, created_by, created_at) VALUES ('INC-000001',"
            " '2026-01-01', '2026-01-01', 'sam', 'minor', 'Cut hand', 'sam', '2026-01-01')"
        )
    bad_statements += [
        "INSERT INTO certification_requirements (certification_type_id, job_kind, role,"
        " created_by, created_at) VALUES (1, 'erect', 'scaffolder', 'sam', '2026-01-01')",
        # Hazard scores reconcile and residual never exceeds initial.
        "INSERT INTO risk_assessment_hazards (risk_assessment_id, hazard, likelihood,"
        " severity, initial_score, controls, residual_likelihood, residual_severity,"
        " residual_score, created_at) VALUES (1, 'Fall', 3, 5, 14, 'Harness', 1, 5, 5,"
        " '2026-01-01')",
        "INSERT INTO risk_assessment_hazards (risk_assessment_id, hazard, likelihood,"
        " severity, initial_score, controls, residual_likelihood, residual_severity,"
        " residual_score, created_at) VALUES (1, 'Fall', 1, 5, 5, 'Harness', 3, 5, 15,"
        " '2026-01-01')",
        # Corrective action closure carries who and when.
        "INSERT INTO corrective_actions (incident_id, description, owner, due_on, status,"
        " created_by, created_at) VALUES (1, 'Brief crew', 'sam', '2026-01-10', 'done',"
        " 'sam', '2026-01-01')",
    ]
    for statement in bad_statements:
        with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute(statement)
