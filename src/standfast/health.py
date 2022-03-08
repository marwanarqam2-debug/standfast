"""Database health check, for operators and container healthchecks.

Reports whether the database exists, is a Standfast database, is at the
schema version this build supports, passes SQLite's integrity check and
has no foreign-key violations. Unlike other commands it does not raise
for an unhealthy database: it returns ``status: "error"`` with the
reason, and the CLI maps that to exit code 2.
"""

from __future__ import annotations

import sqlite3

from standfast import __version__
from standfast.errors import StandfastError
from standfast.migrations import MIGRATIONS
from standfast.store import Database, Row, fetch_one


def health_check(db: Database) -> Row:
    supported = MIGRATIONS[-1][0]
    report: Row = {
        "status": "ok",
        "version": __version__,
        "database": str(db.path),
        "schema_version": None,
        "supported_schema_version": supported,
        "integrity": None,
        "foreign_key_violations": None,
    }
    try:
        db.require_initialised()
        with db.read() as conn:
            row = fetch_one(conn, "SELECT MAX(version) AS v FROM schema_migrations")
            report["schema_version"] = int(row["v"]) if row and row["v"] else 0
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            report["integrity"] = str(integrity[0]) if integrity else None
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            report["foreign_key_violations"] = len(violations)
    except (StandfastError, sqlite3.Error) as exc:
        report["status"] = "error"
        report["detail"] = str(exc)
        return report
    if report["schema_version"] != supported:
        report["status"] = "error"
        report["detail"] = (
            f"schema version {report['schema_version']} is not the supported "
            f"{supported}; run 'standfast init' to apply migrations"
        )
    elif report["integrity"] != "ok":
        report["status"] = "error"
        report["detail"] = f"integrity check failed: {report['integrity']}"
    elif report["foreign_key_violations"]:
        report["status"] = "error"
        report["detail"] = f"{report['foreign_key_violations']} foreign-key violation(s) found"
    return report
