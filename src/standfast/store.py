"""SQLite persistence: migrations, transactions and the audit trail.

One database file is the whole system of record for a yard. The rules that
matter here:

* The file is created with ``0600`` permissions; hire contracts and customer
  details are not world-readable.
* Migrations (standfast.migrations) are append-only and
  contiguity-checked. A database from a newer Standfast is refused
  rather than guessed at.
* Every multi-row write runs in one ``BEGIN IMMEDIATE`` transaction, and
  check-then-write rules re-read inside that lock, so two terminals cannot
  both promise the last fifty boards.
* Every mutation writes an audit row naming the actor, in the same
  transaction as the change itself.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from standfast.errors import DatabaseError
from standfast.migrations import MIGRATIONS
from standfast.store_lifecycle import status_counts, status_totals, transition_row
from standfast.store_rows import (
    Row,
    fetch_all,
    fetch_one,
    fetch_required,
    filtered_rows,
    require_row,
)
from standfast.validate import require_actor

__all__ = [
    "MIGRATIONS",
    "Database",
    "Row",
    "fetch_all",
    "fetch_one",
    "fetch_required",
    "filtered_rows",
    "require_row",
    "status_counts",
    "status_totals",
    "transition_row",
]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Database:
    """A Standfast SQLite database at ``path``."""

    def __init__(self, path: str | Path, *, now_fn: Callable[[], datetime] = _utc_now) -> None:
        self.path = Path(path)
        self._now_fn = now_fn
        self._tx_conn: sqlite3.Connection | None = None
        self._tx_depth = 0

    def now_iso(self) -> str:
        return self._now_fn().astimezone(timezone.utc).isoformat(timespec="seconds")

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(self.path, timeout=30.0)
        except sqlite3.Error as exc:
            raise DatabaseError(f"cannot open database {self.path}: {exc}") from exc
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def initialise(self) -> int:
        """Create the database if needed and apply pending migrations.

        Returns the resulting schema version. Safe to run repeatedly.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existed = self.path.exists()
        conn = self._connect()
        try:
            if not existed:
                os.chmod(self.path, 0o600)
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {int(row[0]) for row in conn.execute("SELECT version FROM schema_migrations")}
            known = [version for version, _ in MIGRATIONS]
            if applied and max(applied) > max(known):
                raise DatabaseError(
                    f"database schema version {max(applied)} is newer than this "
                    f"Standfast supports ({max(known)}); upgrade Standfast",
                    code="schema_too_new",
                )
            expected = list(range(1, max(applied) + 1)) if applied else []
            if sorted(applied) != expected:
                raise DatabaseError(
                    f"database migrations are not contiguous: {sorted(applied)}",
                    code="schema_not_contiguous",
                )
            pending = [(v, s) for v, s in MIGRATIONS if v not in applied]
            if pending:
                # All pending migrations in one transaction: a fresh
                # database no longer pays a WAL commit per migration,
                # and an upgrade is all-or-nothing rather than
                # stopping halfway. The failing version is still
                # named. Foreign keys are off for the duration --
                # the documented SQLite procedure for migrations
                # that rebuild a table (widening a CHECK), where
                # the implicit delete on DROP would otherwise fail
                # against referencing rows -- and integrity is
                # proven with foreign_key_check before commit, so
                # nothing lands unless every reference still holds.
                conn.execute("PRAGMA foreign_keys = OFF")
                conn.execute("BEGIN IMMEDIATE")
                version = pending[0][0]
                try:
                    for version, script in pending:
                        for statement in _split_statements(script):
                            conn.execute(statement)
                        conn.execute(
                            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                            (version, self.now_iso()),
                        )
                    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                    if violations:
                        raise DatabaseError(
                            f"migration {version} left {len(violations)} foreign-key "
                            "violation(s) and was rolled back",
                            code="migration_failed",
                        )
                    conn.execute("COMMIT")
                except sqlite3.Error as exc:
                    _rollback_if_open(conn)
                    raise DatabaseError(
                        f"migration {version} failed and was rolled back: {exc}",
                        code="migration_failed",
                    ) from exc
                except BaseException:
                    _rollback_if_open(conn)
                    raise
                finally:
                    conn.execute("PRAGMA foreign_keys = ON")
            return max(known)
        finally:
            conn.close()

    def require_initialised(self) -> None:
        if not self.path.exists():
            raise DatabaseError(
                f"database {self.path} does not exist; run 'standfast init' first",
                code="database_missing",
            )
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
            ).fetchone()
            if row is None:
                raise DatabaseError(
                    f"{self.path} is not a Standfast database", code="database_not_standfast"
                )
        except sqlite3.Error as exc:
            raise DatabaseError(f"cannot read database {self.path}: {exc}") from exc
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One write transaction. Nested calls join the outer transaction."""
        if self._tx_conn is not None:
            self._tx_depth += 1
            try:
                yield self._tx_conn
            finally:
                self._tx_depth -= 1
            return
        self.require_initialised()
        conn = self._connect()
        self._tx_conn = conn
        self._tx_depth = 1
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                _rollback_if_open(conn)
                raise
            conn.execute("COMMIT")
        finally:
            self._tx_conn = None
            self._tx_depth = 0
            conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        self.require_initialised()
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def audit(
        self,
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: int | None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """Record one mutation in the audit trail, in its transaction.

        Positional like a log call -- ``db.audit(conn, actor,
        "hire.create", "hire", hire_id, {...})`` -- because every
        mutation in the system writes one and the keyword form made
        each of those sites an eight-line block restating the field
        names. The actor is re-validated here so no caller can audit
        anonymously by forgetting its own check.
        """
        conn.execute(
            "INSERT INTO audit_log (actor, action, entity_type, entity_id, detail, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                require_actor(actor),
                action,
                entity_type,
                entity_id,
                json.dumps(detail or {}, sort_keys=True),
                self.now_iso(),
            ),
        )


def _rollback_if_open(conn: sqlite3.Connection) -> None:
    """Roll back only when a transaction is actually open.

    A storage failure can abort the transaction underneath us
    (the round-35 gate saw a disk I/O error do exactly that);
    issuing ROLLBACK then raises "no transaction is active" and
    masks the real error. The original failure is the one the
    operator needs, so the rollback is conditional.
    """
    if conn.in_transaction:
        conn.execute("ROLLBACK")


def _split_statements(script: str) -> list[str]:
    return [part.strip() for part in script.split(";") if part.strip()]
