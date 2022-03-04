"""SQLite persistence: migrations, transactions and the audit trail.

One database file is the whole system of record for a yard. The rules that
matter here:

* The file is created with ``0600`` permissions; hire contracts and customer
  details are not world-readable.
* Migrations are append-only and contiguity-checked. A database from a
  newer Standfast is refused rather than guessed at.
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

from standfast.errors import DatabaseError
from standfast.validate import require_actor

Row = dict[str, Any]

# Append-only. Never edit a shipped migration; add the next number.
MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            contact_name TEXT,
            email TEXT,
            phone TEXT,
            address TEXT,
            credit_limit_cents INTEGER NOT NULL DEFAULT 0
                CHECK (credit_limit_cents >= 0),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'on_hold', 'closed')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE sites (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            name TEXT NOT NULL,
            address TEXT,
            access_notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE components (
            id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT,
            stock_total INTEGER NOT NULL DEFAULT 0 CHECK (stock_total >= 0),
            stock_damaged INTEGER NOT NULL DEFAULT 0 CHECK (stock_damaged >= 0),
            stock_lost INTEGER NOT NULL DEFAULT 0 CHECK (stock_lost >= 0),
            weekly_hire_rate_cents INTEGER NOT NULL DEFAULT 0
                CHECK (weekly_hire_rate_cents >= 0),
            replacement_cost_cents INTEGER NOT NULL DEFAULT 0
                CHECK (replacement_cost_cents >= 0),
            weight_grams INTEGER NOT NULL DEFAULT 0 CHECK (weight_grams >= 0),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'retired')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE hires (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            site_id INTEGER REFERENCES sites(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'reserved', 'on_hire', 'off_hired',
                                  'closed', 'cancelled')),
            start_date TEXT NOT NULL,
            expected_end_date TEXT NOT NULL,
            actual_end_date TEXT,
            deposit_cents INTEGER NOT NULL DEFAULT 0 CHECK (deposit_cents >= 0),
            notes TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE hire_lines (
            id INTEGER PRIMARY KEY,
            hire_id INTEGER NOT NULL REFERENCES hires(id),
            component_id INTEGER NOT NULL REFERENCES components(id),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            weekly_rate_cents INTEGER NOT NULL CHECK (weekly_rate_cents >= 0),
            returned_quantity INTEGER NOT NULL DEFAULT 0
                CHECK (returned_quantity >= 0),
            damaged_quantity INTEGER NOT NULL DEFAULT 0
                CHECK (damaged_quantity >= 0),
            lost_quantity INTEGER NOT NULL DEFAULT 0 CHECK (lost_quantity >= 0),
            UNIQUE (hire_id, component_id)
        );
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id INTEGER,
            detail TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_sites_customer ON sites(customer_id);
        CREATE INDEX idx_hires_customer ON hires(customer_id);
        CREATE INDEX idx_hires_status ON hires(status);
        CREATE INDEX idx_hire_lines_hire ON hire_lines(hire_id);
        CREATE INDEX idx_hire_lines_component ON hire_lines(component_id);
        CREATE INDEX idx_audit_entity ON audit_log(entity_type, entity_id);
        """,
    ),
    (
        2,
        """
        CREATE VIEW component_availability AS
        SELECT c.*,
            COALESCE((
                SELECT SUM(hl.quantity - hl.returned_quantity
                           - hl.damaged_quantity - hl.lost_quantity)
                FROM hire_lines hl
                JOIN hires h ON h.id = hl.hire_id
                WHERE hl.component_id = c.id
                  AND h.status IN ('reserved', 'on_hire')
            ), 0) AS committed,
            c.stock_total - c.stock_damaged - c.stock_lost - COALESCE((
                SELECT SUM(hl.quantity - hl.returned_quantity
                           - hl.damaged_quantity - hl.lost_quantity)
                FROM hire_lines hl
                JOIN hires h ON h.id = hl.hire_id
                WHERE hl.component_id = c.id
                  AND h.status IN ('reserved', 'on_hire')
            ), 0) AS available
        FROM components c;
        """,
    ),
    (
        3,
        """
        CREATE TABLE crews (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'inactive')),
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE crew_members (
            id INTEGER PRIMARY KEY,
            crew_id INTEGER NOT NULL REFERENCES crews(id),
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'scaffolder'
                CHECK (role IN ('supervisor', 'advanced', 'scaffolder',
                                'labourer', 'driver')),
            phone TEXT,
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            created_at TEXT NOT NULL,
            UNIQUE (crew_id, name)
        );
        CREATE TABLE vehicles (
            id INTEGER PRIMARY KEY,
            registration TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL DEFAULT 'truck'
                CHECK (kind IN ('truck', 'flatbed', 'van', 'pickup', 'other')),
            capacity_kg INTEGER NOT NULL DEFAULT 0 CHECK (capacity_kg >= 0),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'maintenance', 'retired')),
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE jobs (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL
                CHECK (kind IN ('erect', 'dismantle', 'inspect', 'deliver',
                                'collect', 'repair')),
            hire_id INTEGER REFERENCES hires(id),
            customer_id INTEGER REFERENCES customers(id),
            site_id INTEGER REFERENCES sites(id),
            crew_id INTEGER REFERENCES crews(id),
            vehicle_id INTEGER REFERENCES vehicles(id),
            scheduled_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL CHECK (end_time > start_time),
            status TEXT NOT NULL DEFAULT 'scheduled'
                CHECK (status IN ('scheduled', 'in_progress', 'completed',
                                  'cancelled')),
            notes TEXT,
            cancel_reason TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT
        );
        CREATE TABLE inspections (
            id INTEGER PRIMARY KEY,
            hire_id INTEGER NOT NULL REFERENCES hires(id),
            job_id INTEGER REFERENCES jobs(id),
            inspector TEXT NOT NULL,
            inspected_on TEXT NOT NULL,
            result TEXT NOT NULL CHECK (result IN ('pass', 'fail', 'advisory')),
            next_due_date TEXT NOT NULL CHECK (next_due_date > inspected_on),
            override_reason TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE inspection_defects (
            id INTEGER PRIMARY KEY,
            inspection_id INTEGER NOT NULL REFERENCES inspections(id),
            description TEXT NOT NULL,
            severity TEXT NOT NULL CHECK (severity IN ('minor', 'major', 'critical')),
            status TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'resolved')),
            resolved_at TEXT,
            resolved_by TEXT,
            resolution_note TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_crew_members_crew ON crew_members(crew_id);
        CREATE INDEX idx_jobs_date_status ON jobs(scheduled_date, status);
        CREATE INDEX idx_jobs_crew_date ON jobs(crew_id, scheduled_date);
        CREATE INDEX idx_jobs_vehicle_date ON jobs(vehicle_id, scheduled_date);
        CREATE INDEX idx_jobs_hire ON jobs(hire_id);
        CREATE INDEX idx_inspections_hire ON inspections(hire_id, inspected_on);
        CREATE INDEX idx_inspections_due ON inspections(next_due_date);
        CREATE INDEX idx_defects_inspection ON inspection_defects(inspection_id, status);
        """,
    ),
    (
        4,
        """
        ALTER TABLE customers ADD COLUMN payment_terms_days INTEGER NOT NULL
            DEFAULT 30 CHECK (payment_terms_days BETWEEN 0 AND 365);
        CREATE TABLE invoices (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            hire_id INTEGER REFERENCES hires(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'issued', 'void')),
            issued_on TEXT,
            due_on TEXT,
            payment_terms_days INTEGER NOT NULL DEFAULT 30
                CHECK (payment_terms_days BETWEEN 0 AND 365),
            tax_rate_basis_points INTEGER NOT NULL DEFAULT 0
                CHECK (tax_rate_basis_points BETWEEN 0 AND 10000),
            subtotal_cents INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_cents >= 0),
            tax_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_cents >= 0),
            deposit_applied_cents INTEGER NOT NULL DEFAULT 0
                CHECK (deposit_applied_cents >= 0),
            total_cents INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            void_reason TEXT,
            voided_on TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK (total_cents = subtotal_cents + tax_cents - deposit_applied_cents),
            CHECK (status != 'issued' OR (issued_on IS NOT NULL AND due_on IS NOT NULL
                                          AND due_on >= issued_on)),
            CHECK (status != 'void' OR void_reason IS NOT NULL)
        );
        CREATE TABLE invoice_lines (
            id INTEGER PRIMARY KEY,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            hire_line_id INTEGER REFERENCES hire_lines(id),
            kind TEXT NOT NULL
                CHECK (kind IN ('hire', 'damage', 'loss', 'transport', 'manual')),
            description TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            weeks INTEGER NOT NULL DEFAULT 1 CHECK (weeks > 0),
            unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
            amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
            created_at TEXT NOT NULL,
            CHECK (amount_cents = quantity * weeks * unit_price_cents)
        );
        CREATE TABLE payments (
            id INTEGER PRIMARY KEY,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            paid_on TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            method TEXT NOT NULL DEFAULT 'bank_transfer'
                CHECK (method IN ('bank_transfer', 'card', 'cash', 'cheque', 'other')),
            reference TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE credit_notes (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            issued_on TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            reason TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_invoices_customer ON invoices(customer_id, status);
        CREATE INDEX idx_invoices_hire ON invoices(hire_id, status);
        CREATE INDEX idx_invoices_due ON invoices(status, due_on);
        CREATE INDEX idx_invoice_lines_invoice ON invoice_lines(invoice_id);
        CREATE INDEX idx_invoice_lines_hire_line ON invoice_lines(hire_line_id);
        CREATE INDEX idx_payments_invoice ON payments(invoice_id, paid_on);
        CREATE INDEX idx_credit_notes_invoice ON credit_notes(invoice_id, issued_on);
        """,
    ),
    (
        5,
        """
        CREATE TABLE quotes (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            site_id INTEGER REFERENCES sites(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'sent', 'accepted', 'rejected',
                                  'expired', 'converted')),
            valid_until TEXT NOT NULL,
            hire_start_date TEXT NOT NULL,
            hire_end_date TEXT NOT NULL CHECK (hire_end_date >= hire_start_date),
            hire_weeks INTEGER NOT NULL CHECK (hire_weeks > 0),
            deposit_cents INTEGER NOT NULL DEFAULT 0 CHECK (deposit_cents >= 0),
            tax_rate_basis_points INTEGER NOT NULL DEFAULT 0
                CHECK (tax_rate_basis_points BETWEEN 0 AND 10000),
            subtotal_cents INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_cents >= 0),
            tax_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_cents >= 0),
            total_cents INTEGER NOT NULL DEFAULT 0 CHECK (total_cents >= 0),
            design_json TEXT,
            notes TEXT,
            sent_on TEXT,
            accepted_on TEXT,
            rejected_on TEXT,
            expired_on TEXT,
            converted_on TEXT,
            converted_hire_id INTEGER UNIQUE REFERENCES hires(id),
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK (total_cents = subtotal_cents + tax_cents),
            CHECK (status != 'converted' OR converted_hire_id IS NOT NULL),
            CHECK (converted_hire_id IS NULL OR status = 'converted'),
            CHECK (status NOT IN ('sent', 'accepted', 'converted')
                   OR sent_on IS NOT NULL),
            CHECK (status NOT IN ('accepted', 'converted')
                   OR accepted_on IS NOT NULL),
            CHECK (accepted_on IS NULL OR sent_on IS NULL
                   OR accepted_on >= sent_on),
            CHECK (rejected_on IS NULL OR sent_on IS NULL
                   OR rejected_on >= sent_on)
        );
        CREATE TABLE quote_lines (
            id INTEGER PRIMARY KEY,
            quote_id INTEGER NOT NULL REFERENCES quotes(id),
            component_id INTEGER REFERENCES components(id),
            kind TEXT NOT NULL
                CHECK (kind IN ('component', 'transport', 'erection',
                                'dismantle', 'manual')),
            sku TEXT,
            description TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            weeks INTEGER NOT NULL DEFAULT 1 CHECK (weeks > 0),
            weekly_rate_cents INTEGER NOT NULL CHECK (weekly_rate_cents >= 0),
            amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
            created_at TEXT NOT NULL,
            CHECK (amount_cents = quantity * weeks * weekly_rate_cents),
            CHECK ((kind = 'component') = (component_id IS NOT NULL)),
            CHECK ((kind = 'component') = (sku IS NOT NULL))
        );
        CREATE INDEX idx_quotes_customer ON quotes(customer_id, status);
        CREATE INDEX idx_quotes_status ON quotes(status, valid_until);
        CREATE INDEX idx_quote_lines_quote ON quote_lines(quote_id);
        CREATE INDEX idx_quote_lines_component ON quote_lines(component_id);
        """,
    ),
)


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
            for version, script in MIGRATIONS:
                if version in applied:
                    continue
                conn.execute("BEGIN IMMEDIATE")
                try:
                    for statement in _split_statements(script):
                        conn.execute(statement)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, self.now_iso()),
                    )
                    conn.execute("COMMIT")
                except sqlite3.Error as exc:
                    conn.execute("ROLLBACK")
                    raise DatabaseError(
                        f"migration {version} failed and was rolled back: {exc}",
                        code="migration_failed",
                    ) from exc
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
        *,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: int | None,
        detail: dict[str, Any] | None = None,
    ) -> None:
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
