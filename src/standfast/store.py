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
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from standfast.errors import DatabaseError, NotFoundError
from standfast.migrations import MIGRATIONS
from standfast.validate import require_actor, require_status

Row = dict[str, Any]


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
                    conn.execute("ROLLBACK")
                    raise DatabaseError(
                        f"migration {version} failed and was rolled back: {exc}",
                        code="migration_failed",
                    ) from exc
                except BaseException:
                    conn.execute("ROLLBACK")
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
                conn.execute("ROLLBACK")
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


def _split_statements(script: str) -> list[str]:
    return [part.strip() for part in script.split(";") if part.strip()]


def fetch_one(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> Row | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def fetch_all(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> list[Row]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def require_row(
    conn: sqlite3.Connection,
    sql: str,
    params: Sequence[Any],
    message: str,
    *,
    code: str,
) -> Row:
    """Fetch one row or raise the caller's typed not-found error.

    Every domain module used to repeat fetch/check/raise/return for its
    ``_x_row`` helper; the message and stable code stay with the caller,
    the mechanics live here. ``sql`` is always a caller constant with
    bound parameters, never assembled from input.
    """
    row = fetch_one(conn, sql, params)
    if row is None:
        raise NotFoundError(message, code=code)
    return row


def filtered_rows(
    db: Database,
    base_sql: str,
    *,
    filters: dict[str, Any] | None = None,
    suffix: str = "",
) -> list[Row]:
    """Run a list query with optional equality/range filters.

    ``filters`` maps a clause template (``"status = ?"``,
    ``"due_on <= ?"``) to its bound value; ``None`` values skip
    the clause. ``base_sql``, clause templates and ``suffix`` are
    caller constants, never input; values are bound parameters.
    This replaces the clauses/params/where boilerplate every
    ``list_*`` service used to repeat.
    """
    clauses: list[str] = []
    params: list[Any] = []
    for clause, value in (filters or {}).items():
        if value is not None:
            clauses.append(clause)
            params.append(value)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(conn, f"{base_sql}{where}{suffix}", tuple(params))


def fetch_required(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> Row:
    """Fetch a row the caller has just written or already proven.

    Replaces the fetch/assert/return triple that followed inserts
    and updates across the domain modules. A missing row here is a
    programming error, not user input, so it raises ``AssertionError``
    with the query named rather than a typed domain error.
    """
    row = fetch_one(conn, sql, params)
    if row is None:
        raise AssertionError(f"expected row missing for query: {sql}")
    return row


# Tables whose rows carry a lifecycle ``status`` column that summary
# reports count. Identifiers are never taken from input: the table
# and amount column must be named here, in code, or the helper
# refuses -- the same closed-allowlist rule as references.py.
_STATUS_COUNT_TABLES = frozenset(
    {
        "approval_chains",
        "assets",
        "budgets",
        "call_off_orders",
        "capacity_plans",
        "chart_of_accounts",
        "deduction_rules",
        "waiver_products",
        "checklist_inspections",
        "compliance_obligations",
        "contracts",
        "crews",
        "cross_hire_orders",
        "customers",
        "design_templates",
        "designs",
        "disposal_lots",
        "disputes",
        "erection_plans",
        "gate_movements",
        "hire_waivers",
        "hires",
        "hire_extension_requests",
        "hp_agreements",
        "incident_investigations",
        "insurance_claims",
        "insurance_policies",
        "intake_orders",
        "investigation_recommendations",
        "jobs",
        "journal_periods",
        "kits",
        "notifications",
        "onboarding_cases",
        "optimisation_runs",
        "pay_runs",
        "portal_access_grants",
        "portal_packs",
        "price_lists",
        "programmes",
        "quality_audits",
        "quality_corrective_actions",
        "quotes",
        "report_definitions",
        "roster_periods",
        "route_plans",
        "scaffold_tags",
        "service_requests",
        "simulation_scenarios",
        "snags",
        "subcontractor_invoices",
        "subcontractor_rates",
        "subcontractor_work_orders",
        "subcontractors",
        "tagged_units",
        "tenders",
        "test_regimes",
        "timesheets",
        "training_bookings",
        "transfer_orders",
        "vehicle_inspections",
        "vehicles",
        "waste_consignments",
        "weather_records",
        "webhook_events",
        "yard_audits",
    }
)
_STATUS_AMOUNT_COLUMNS = frozenset({"amount_cents", "total_cents"})
_STATUS_COLUMNS = frozenset({"status", "result", "kind"})


def status_counts(
    conn: sqlite3.Connection,
    table: str,
    statuses: tuple[str, ...],
    *,
    column: str = "status",
) -> dict[str, int]:
    """Row counts per lifecycle status, zero-filled.

    Every summary report used to repeat the same GROUP BY query
    plus a zero-fill dict; the contract -- every named status
    present, zero when none -- lives here. A status in the table
    but not named by the caller is a schema/code mismatch and is
    surfaced, never silently dropped or folded in.
    """
    if table not in _STATUS_COUNT_TABLES:
        raise AssertionError(f"status_counts table not allowlisted: {table}")
    if column not in _STATUS_COLUMNS:
        raise AssertionError(f"status_counts column not allowlisted: {column}")
    counts = {status: 0 for status in statuses}
    query = f"SELECT {column} AS bucket, COUNT(*) AS n FROM {table} GROUP BY {column}"  # noqa: S608 - allowlisted identifiers
    for row in fetch_all(conn, query):
        status = str(row["bucket"])
        if status not in counts:
            raise AssertionError(f"{table} holds unnamed status {status!r}")
        counts[status] = int(row["n"])
    return counts


def status_totals(
    conn: sqlite3.Connection,
    table: str,
    statuses: tuple[str, ...],
    amount_column: str,
) -> dict[str, dict[str, int]]:
    """Count and exact-cent total per lifecycle status, zero-filled."""
    if table not in _STATUS_COUNT_TABLES:
        raise AssertionError(f"status_totals table not allowlisted: {table}")
    if amount_column not in _STATUS_AMOUNT_COLUMNS:
        raise AssertionError(f"status_totals column not allowlisted: {amount_column}")
    totals = {status: {"count": 0, "amount_cents": 0} for status in statuses}
    # Allowlisted table and column only; values stay bound elsewhere.
    query = (
        f"SELECT status, COUNT(*) AS n, COALESCE(SUM({amount_column}), 0)"  # noqa: S608
        f" AS cents FROM {table} GROUP BY status"
    )
    for row in fetch_all(conn, query):
        status = str(row["status"])
        if status not in totals:
            raise AssertionError(f"{table} holds unnamed status {status!r}")
        totals[status] = {"count": int(row["n"]), "amount_cents": int(row["cents"])}
    return totals


# Columns a lifecycle transition may write beside ``status`` itself:
# the decision stamps every lifecycle repeats (who/when/why). A
# transition naming anything else is a programming error, refused
# here rather than assembled into SQL.
_TRANSITION_COLUMNS = frozenset(
    {
        "status",
        "cancel_reason",
        "cancelled_by",
        "cancelled_at",
        "cancelled_on",
        "closed_by",
        "closed_at",
        "closed_on",
        "completed_by",
        "completed_at",
        "completed_on",
        "decided_by",
        "decided_at",
        "decided_on",
        "decision_reason",
        "archived_by",
        "archived_at",
        "archived_on",
        "revoked_by",
        "revoked_at",
        "revoked_on",
        "revoke_reason",
        "rejected_by",
        "rejected_at",
        "rejected_on",
        "rejection_reason",
        "approved_by",
        "approved_at",
        "approved_on",
        "withdrawn_by",
        "withdrawn_at",
        "withdrawn_on",
        "withdraw_reason",
        "applied_by",
        "applied_at",
        "applied_on",
        "expired_by",
        "expired_at",
        "void_reason",
        "voided_by",
        "voided_at",
        "reason",
        "notes",
    }
)


def transition_row(
    db: Database,
    actor: str,
    table: str,
    row_id: int,
    fetch: Callable[[sqlite3.Connection, int], Row],
    allowed: tuple[str, ...],
    updates: dict[str, Any],
    *,
    action: str,
    entity_type: str,
    code: str,
    label: str = "",
    tail: str = "",
    message: Callable[[Row], str] | None = None,
    detail: dict[str, Any] | Callable[[Row], dict[str, Any]] | None = None,
) -> Row:
    """One lifecycle transition: guard, update, audit, re-read.

    Every simple lifecycle step (pause, archive, cancel, reject)
    used to repeat the same transaction block: re-read the row
    inside ``BEGIN IMMEDIATE``, refuse a status that forbids the
    step with the caller's stable code and message shape, write
    the new status and its decision stamps, audit with the actor,
    and return the fresh row. The caller states what differs --
    table, allowed-from statuses, the columns written, the audit
    action and the message label/tail; the mechanics live here.
    Table and column identifiers come only from the closed
    allowlists above, never from input; values stay bound.
    """
    if table not in _STATUS_COUNT_TABLES:
        raise AssertionError(f"transition_row table not allowlisted: {table}")
    unknown = sorted(set(updates) - _TRANSITION_COLUMNS)
    if unknown or "status" not in updates:
        raise AssertionError(f"transition_row updates not allowlisted: {sorted(updates)}")
    actor = require_actor(actor)
    assignments = ", ".join(f"{column} = ?" for column in updates)
    with db.transaction() as conn:
        row = fetch(conn, row_id)
        require_status(
            row, allowed, message(row) if message else None, code=code, label=label, tail=tail
        )
        conn.execute(
            f"UPDATE {table} SET {assignments} WHERE id = ?",  # noqa: S608 - allowlisted identifiers
            (*updates.values(), row_id),
        )
        db.audit(
            conn, actor, action, entity_type, row_id, detail(row) if callable(detail) else detail
        )
        return fetch(conn, row_id)
