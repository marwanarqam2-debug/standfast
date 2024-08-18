from __future__ import annotations

import os
import stat
import sys

import pytest

from standfast.errors import DatabaseError, NotFoundError
from standfast.store import (
    MIGRATIONS,
    Database,
    fetch_all,
    fetch_one,
    fetch_required,
    require_row,
)


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_initialise_creates_private_database_and_is_idempotent(tmp_path) -> None:
    path = tmp_path / "nested" / "yard.db"
    database = Database(path)
    version = database.initialise()
    assert version == MIGRATIONS[-1][0]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert database.initialise() == version
    with database.read() as conn:
        rows = fetch_all(conn, "SELECT version FROM schema_migrations ORDER BY version")
    assert [row["version"] for row in rows] == [v for v, _ in MIGRATIONS]


def test_missing_database_is_a_typed_error(tmp_path) -> None:
    database = Database(tmp_path / "nope.db")
    with pytest.raises(DatabaseError) as raised:
        database.require_initialised()
    assert raised.value.code == "database_missing"
    assert raised.value.exit_code == 2


def test_transaction_rolls_back_on_failure(db: Database, actor: str) -> None:
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)",
            ("Acme", db.now_iso()),
        )
        raise RuntimeError("crash mid-write")
    with db.read() as conn:
        assert fetch_one(conn, "SELECT COUNT(*) AS n FROM customers") == {"n": 0}


def test_nested_transaction_joins_outer(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)", ("Outer", db.now_iso())
        )
        with db.transaction() as inner:
            assert inner is conn
            inner.execute(
                "INSERT INTO customers (name, created_at) VALUES (?, ?)",
                ("Inner", db.now_iso()),
            )
    with db.read() as conn:
        names = [r["name"] for r in fetch_all(conn, "SELECT name FROM customers ORDER BY id")]
    assert names == ["Outer", "Inner"]


def test_audit_records_actor(db: Database, actor: str) -> None:
    with db.transaction() as conn:
        db.audit(conn, actor, "customer.create", "customer", 1, {"name": "Acme"})
    with db.read() as conn:
        row = fetch_one(conn, "SELECT actor, action, detail FROM audit_log")
    assert row is not None
    assert row["actor"] == "sam"
    assert row["action"] == "customer.create"
    assert '"Acme"' in row["detail"]


def test_migration_3_upgrades_existing_database_and_keeps_data(tmp_path) -> None:
    """A v2 yard database gains jobs/inspections tables without losing rows."""
    import sqlite3

    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:2]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, created_at) VALUES (?, ?)",
        ("Acme Builders", "2026-01-01T00:00:00+00:00"),
    )
    conn.commit()
    conn.close()

    database = Database(path)
    assert database.initialise() == MIGRATIONS[-1][0]
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name FROM customers WHERE id = 1")
    assert {
        "crews",
        "crew_members",
        "vehicles",
        "jobs",
        "inspections",
        "inspection_defects",
    } <= tables
    assert customer == {"name": "Acme Builders"}


def test_migration_3_constraints_reject_bad_rows(db: Database) -> None:
    import sqlite3

    with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO jobs (reference, kind, scheduled_date, start_time, end_time,"
            " created_by, created_at) VALUES ('JOB-X', 'erect', '2026-01-05',"
            " '12:00', '12:00', 'sam', ?)",
            (db.now_iso(),),
        )


def test_migration_4_upgrades_existing_database_and_keeps_data(tmp_path) -> None:
    """A v3 yard database gains invoicing tables and customer terms intact."""
    import sqlite3

    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:3]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, credit_limit_cents, created_at) VALUES (?, ?, ?)",
        ("Acme Builders", 250000, "2026-01-01T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO hires (reference, customer_id, start_date, expected_end_date,"
        " deposit_cents, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "SF-000001",
            1,
            "2026-01-05",
            "2026-01-19",
            50000,
            "sam",
            "2026-01-01T00:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    database = Database(path)
    assert database.initialise() == MIGRATIONS[-1][0]
    assert database.initialise() == MIGRATIONS[-1][0]
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(
            read_conn, "SELECT name, credit_limit_cents, payment_terms_days FROM customers"
        )
        hire = fetch_one(read_conn, "SELECT reference, deposit_cents FROM hires")
    assert {"invoices", "invoice_lines", "payments", "credit_notes"} <= tables
    # Existing customers gain the standard 30-day terms; nothing else moves.
    assert customer == {
        "name": "Acme Builders",
        "credit_limit_cents": 250000,
        "payment_terms_days": 30,
    }
    assert hire == {"reference": "SF-000001", "deposit_cents": 50000}


def test_migration_4_constraints_reject_bad_rows(db: Database, actor: str) -> None:
    import sqlite3

    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)", ("Acme", db.now_iso())
        )
        conn.execute(
            "INSERT INTO invoices (reference, customer_id, created_by, created_at)"
            " VALUES ('INV-000001', 1, ?, ?)",
            (actor, db.now_iso()),
        )
    bad_statements = [
        # Totals must reconcile: total = subtotal + tax - deposit applied.
        "INSERT INTO invoices (reference, customer_id, subtotal_cents, total_cents,"
        " created_by, created_at) VALUES ('INV-X1', 1, 100, 99, 'sam', '2026-01-01')",
        # An issued invoice must carry issue and due dates.
        "INSERT INTO invoices (reference, customer_id, status, created_by, created_at)"
        " VALUES ('INV-X2', 1, 'issued', 'sam', '2026-01-01')",
        # A void invoice must carry its reason.
        "INSERT INTO invoices (reference, customer_id, status, created_by, created_at)"
        " VALUES ('INV-X3', 1, 'void', 'sam', '2026-01-01')",
        # Tax rate is basis points, so above 10000 (100%) is nonsense.
        "INSERT INTO invoices (reference, customer_id, tax_rate_basis_points,"
        " created_by, created_at) VALUES ('INV-X4', 1, 10001, 'sam', '2026-01-01')",
        # Line amount must equal quantity x weeks x unit price.
        "INSERT INTO invoice_lines (invoice_id, kind, description, quantity, weeks,"
        " unit_price_cents, amount_cents, created_at)"
        " VALUES (1, 'manual', 'Work', 2, 3, 100, 601, '2026-01-01')",
        # Payments and credit notes are strictly positive.
        "INSERT INTO payments (invoice_id, paid_on, amount_cents, created_by, created_at)"
        " VALUES (1, '2026-01-02', 0, 'sam', '2026-01-01')",
        "INSERT INTO credit_notes (reference, invoice_id, issued_on, amount_cents,"
        " reason, created_by, created_at)"
        " VALUES ('CN-X1', 1, '2026-01-02', -5, 'oops', 'sam', '2026-01-01')",
        # Payment terms are bounded.
        "INSERT INTO customers (name, payment_terms_days, created_at)"
        " VALUES ('Slow Payer', 366, '2026-01-01')",
    ]
    for statement in bad_statements:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)


def test_migration_5_upgrades_existing_database_and_keeps_data(tmp_path) -> None:
    """A v4 yard database gains quote tables without losing rows."""
    import sqlite3

    path = tmp_path / "yard.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for version, script in MIGRATIONS[:4]:
        conn.executescript(script)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, "2026-01-01T00:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO customers (name, payment_terms_days, created_at) VALUES (?, ?, ?)",
        ("Acme Builders", 14, "2026-01-01T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO invoices (reference, customer_id, created_by, created_at)"
        " VALUES ('INV-000001', 1, 'sam', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    database = Database(path)
    assert database.initialise() >= 11
    assert database.initialise() >= 11
    with database.read() as read_conn:
        tables = {
            row["name"]
            for row in fetch_all(read_conn, "SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        customer = fetch_one(read_conn, "SELECT name, payment_terms_days FROM customers")
        invoice = fetch_one(read_conn, "SELECT reference FROM invoices")
    assert {"quotes", "quote_lines"} <= tables
    assert customer == {"name": "Acme Builders", "payment_terms_days": 14}
    assert invoice == {"reference": "INV-000001"}


def test_migration_5_constraints_reject_bad_rows(db: Database, actor: str) -> None:
    import sqlite3

    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)", ("Acme", db.now_iso())
        )
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('BOARD-225', 'Scaffold board', 'board', ?)",
            (db.now_iso(),),
        )
        conn.execute(
            "INSERT INTO quotes (reference, customer_id, valid_until, hire_start_date,"
            " hire_end_date, hire_weeks, created_by, created_at)"
            " VALUES ('Q-000001', 1, '2026-02-01', '2026-02-02', '2026-02-16', 2, ?, ?)",
            (actor, db.now_iso()),
        )
    quote = (
        "INSERT INTO quotes (reference, customer_id, valid_until, hire_start_date,"
        " hire_end_date, hire_weeks, created_by, created_at) VALUES ({}, 1,"
        " '2026-02-01', '2026-02-02', '2026-02-16', 2, 'sam', '2026-01-01')"
    )
    bad_statements = [
        # Totals must reconcile: total = subtotal + tax.
        "INSERT INTO quotes (reference, customer_id, valid_until, hire_start_date,"
        " hire_end_date, hire_weeks, subtotal_cents, total_cents, created_by, created_at)"
        " VALUES ('Q-X1', 1, '2026-02-01', '2026-02-02', '2026-02-16', 2, 100, 99,"
        " 'sam', '2026-01-01')",
        # Hire period cannot run backwards.
        quote.format("'Q-X2'").replace("'2026-02-16'", "'2026-02-01'"),
        # A converted quote must name the hire it became.
        "INSERT INTO quotes (reference, customer_id, status, valid_until,"
        " hire_start_date, hire_end_date, hire_weeks, sent_on, accepted_on,"
        " created_by, created_at) VALUES ('Q-X3', 1, 'converted', '2026-02-01',"
        " '2026-02-02', '2026-02-16', 2, '2026-01-02', '2026-01-03', 'sam', '2026-01-01')",
        # A sent quote must record when it was sent.
        "INSERT INTO quotes (reference, customer_id, status, valid_until,"
        " hire_start_date, hire_end_date, hire_weeks, created_by, created_at)"
        " VALUES ('Q-X4', 1, 'sent', '2026-02-01', '2026-02-02', '2026-02-16', 2,"
        " 'sam', '2026-01-01')",
        # Acceptance cannot predate sending.
        "INSERT INTO quotes (reference, customer_id, status, valid_until,"
        " hire_start_date, hire_end_date, hire_weeks, sent_on, accepted_on,"
        " created_by, created_at) VALUES ('Q-X5', 1, 'accepted', '2026-02-01',"
        " '2026-02-02', '2026-02-16', 2, '2026-01-05', '2026-01-04', 'sam', '2026-01-01')",
        # Line amount must equal quantity x weeks x weekly rate.
        "INSERT INTO quote_lines (quote_id, kind, description, quantity, weeks,"
        " weekly_rate_cents, amount_cents, created_at)"
        " VALUES (1, 'manual', 'Work', 2, 3, 100, 601, '2026-01-01')",
        # Component lines must name a component and SKU; manual lines neither.
        "INSERT INTO quote_lines (quote_id, kind, description, quantity,"
        " weekly_rate_cents, amount_cents, created_at)"
        " VALUES (1, 'component', 'Boards', 2, 100, 200, '2026-01-01')",
        "INSERT INTO quote_lines (quote_id, component_id, kind, sku, description,"
        " quantity, weekly_rate_cents, amount_cents, created_at)"
        " VALUES (1, 1, 'transport', 'BOARD-225', 'Delivery', 1, 100, 100, '2026-01-01')",
        # Tax rate is basis points, so above 10000 (100%) is nonsense.
        "INSERT INTO quotes (reference, customer_id, valid_until, hire_start_date,"
        " hire_end_date, hire_weeks, tax_rate_basis_points, created_by, created_at)"
        " VALUES ('Q-X6', 1, '2026-02-01', '2026-02-02', '2026-02-16', 2, 10001,"
        " 'sam', '2026-01-01')",
    ]
    for statement in bad_statements:
        with db.transaction() as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)


def test_require_row_returns_row_or_raises_typed(tmp_path) -> None:
    db = Database(tmp_path / "yard.db")
    db.initialise()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES ('Acme', '2026-01-01T00:00:00+00:00')"
        )
    with db.read() as conn:
        row = require_row(
            conn, "SELECT * FROM customers WHERE id = ?", (1,), "customer 1 missing", code="x"
        )
        assert row["name"] == "Acme"
        try:
            require_row(
                conn,
                "SELECT * FROM customers WHERE id = ?",
                (99,),
                "customer 99 does not exist",
                code="customer_not_found",
            )
        except NotFoundError as exc:
            assert exc.code == "customer_not_found"
            assert "99" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected NotFoundError")


def test_fetch_required_returns_row_and_asserts_when_missing(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)",
            ("Acme", db.now_iso()),
        )
        assert fetch_required(conn, "SELECT name FROM customers") == {"name": "Acme"}
        with pytest.raises(AssertionError, match="expected row missing"):
            fetch_required(conn, "SELECT name FROM customers WHERE id = ?", (999,))


def test_rollback_after_storage_abort_does_not_mask_original_error(db: Database) -> None:
    """Regression (round 35 gate): a storage error aborted the
    transaction, then ROLLBACK raised "no transaction is active"
    and hid the real failure. Committing underneath the context
    manager reproduces the no-open-transaction state."""
    with pytest.raises(ValueError, match="original failure"), db.transaction() as conn:
        conn.execute("COMMIT")
        raise ValueError("original failure")
    # The database is still usable afterwards.
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)",
            ("Acme", db.now_iso()),
        )
    with db.read() as conn:
        assert fetch_one(conn, "SELECT name FROM customers") == {"name": "Acme"}


def test_transaction_rollback_still_discards_writes(db: Database) -> None:
    with pytest.raises(ValueError, match="boom"), db.transaction() as conn:
        conn.execute(
            "INSERT INTO customers (name, created_at) VALUES (?, ?)",
            ("Ghost", db.now_iso()),
        )
        raise ValueError("boom")
    with db.read() as conn:
        assert fetch_all(conn, "SELECT name FROM customers") == []
