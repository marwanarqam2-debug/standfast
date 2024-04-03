"""Chart of accounts: the journal's vocabulary.

Account types are a closed list with a normal balance each way.
System accounts (the ones derivation posts to) are identified by
``system_key`` so a yard can rename or renumber them without
breaking derivation; installing the standard chart is idempotent
and never overwrites a yard's edits. A system account cannot be
archived while derivation needs it -- archive is refused with the
reason, not silently ignored.
"""

from __future__ import annotations

import re
import sqlite3

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import require_actor, require_choice, require_text

ACCOUNT_TYPES = ("asset", "liability", "equity", "revenue", "expense")
NORMAL_BALANCES = ("debit", "credit")
ACCOUNT_STATUSES = ("active", "archived")

# code, name, type, normal balance, system key
STANDARD_ACCOUNTS: tuple[tuple[str, str, str, str, str], ...] = (
    ("1000", "Cash and bank", "asset", "debit", "cash"),
    ("1100", "Accounts receivable", "asset", "debit", "accounts_receivable"),
    ("1110", "Hire-purchase receivable", "asset", "debit", "hp_receivable"),
    ("1500", "Accumulated depreciation", "asset", "credit", "accumulated_depreciation"),
    ("2000", "Customer deposits", "liability", "credit", "customer_deposits"),
    ("2100", "Tax payable", "liability", "credit", "tax_payable"),
    ("2200", "Wages payable", "liability", "credit", "wages_payable"),
    ("2210", "Payroll deductions payable", "liability", "credit", "deductions_payable"),
    ("4000", "Hire revenue", "revenue", "credit", "hire_revenue"),
    ("4100", "Interest income", "revenue", "credit", "interest_income"),
    ("5000", "Depreciation expense", "expense", "debit", "depreciation_expense"),
    ("5100", "Payroll expense", "expense", "debit", "payroll_expense"),
)
SYSTEM_KEYS = tuple(key for *_, key in STANDARD_ACCOUNTS)

_CODE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,19}$")


def _clean_code(code: str) -> str:
    cleaned = code.strip().upper()
    if not _CODE.match(cleaned):
        raise ValidationError(
            f"account code must be 1-20 characters of A-Z, 0-9, dot, dash or underscore: {code!r}",
            code="account_code_invalid",
        )
    return cleaned


def account_row(conn: sqlite3.Connection, account_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM chart_of_accounts WHERE id = ?",
        (account_id,),
        f"account {account_id} does not exist",
        code="account_not_found",
    )


def system_account_id(conn: sqlite3.Connection, system_key: str) -> int:
    """The active account derivation posts to, or a named refusal."""
    row = fetch_one(
        conn,
        "SELECT id FROM chart_of_accounts WHERE system_key = ? AND status = 'active'",
        (system_key,),
    )
    if row is None:
        raise StateError(
            f"no active account for system key {system_key!r};"
            " install the standard chart first (journal accounts install)",
            code="account_system_missing",
        )
    return int(row["id"])


def install_standard_accounts(db: Database, *, actor: str) -> Row:
    """Install any missing standard accounts; never overwrite edits."""
    actor = require_actor(actor)
    installed: list[str] = []
    present: list[str] = []
    with db.transaction() as conn:
        for code, name, account_type, normal, key in STANDARD_ACCOUNTS:
            existing = fetch_one(
                conn,
                "SELECT id FROM chart_of_accounts WHERE system_key = ? OR code = ?",
                (key, code),
            )
            if existing is not None:
                present.append(key)
                continue
            conn.execute(
                "INSERT INTO chart_of_accounts (code, name, account_type,"
                " normal_balance, system_key, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (code, name, account_type, normal, key, actor, db.now_iso()),
            )
            installed.append(key)
        db.audit(
            conn,
            actor=actor,
            action="accounts.install_standard",
            entity_type="chart_of_accounts",
            entity_id=None,
            detail={"installed": installed, "present": present},
        )
    return {"installed": installed, "present": present}


def add_account(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    account_type: str,
    normal_balance: str,
) -> Row:
    actor = require_actor(actor)
    clean_code = _clean_code(code)
    clean_name = require_text(name, field="account name")
    clean_type = require_choice(account_type, ACCOUNT_TYPES, field="account type")
    clean_normal = require_choice(normal_balance, NORMAL_BALANCES, field="normal balance")
    with db.transaction() as conn:
        clash = fetch_one(conn, "SELECT id FROM chart_of_accounts WHERE code = ?", (clean_code,))
        if clash is not None:
            raise ConflictError(
                f"account code {clean_code} already exists", code="account_code_taken"
            )
        cursor = conn.execute(
            "INSERT INTO chart_of_accounts (code, name, account_type,"
            " normal_balance, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (clean_code, clean_name, clean_type, clean_normal, actor, db.now_iso()),
        )
        account_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="accounts.add",
            entity_type="chart_of_account",
            entity_id=account_id,
            detail={"code": clean_code, "account_type": clean_type},
        )
        return account_row(conn, account_id)


def list_accounts(
    db: Database, *, account_type: str | None = None, status: str | None = None
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if account_type is not None:
        clauses.append("account_type = ?")
        params.append(require_choice(account_type, ACCOUNT_TYPES, field="account type"))
    if status is not None:
        clauses.append("status = ?")
        params.append(require_choice(status, ACCOUNT_STATUSES, field="account status"))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            f"SELECT * FROM chart_of_accounts{where} ORDER BY code, id",  # noqa: S608
            tuple(params),
        )


def get_account(db: Database, account_id: int) -> Row:
    with db.read() as conn:
        return account_row(conn, account_id)


def archive_account(db: Database, *, actor: str, account_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = account_row(conn, account_id)
        if row["status"] == "archived":
            raise StateError(f"account {row['code']} is already archived", code="account_archived")
        if row["system_key"] is not None:
            raise StateError(
                f"account {row['code']} is the system account"
                f" {row['system_key']!r} derivation posts to; it cannot be archived",
                code="account_system_archive",
            )
        conn.execute(
            "UPDATE chart_of_accounts SET status = 'archived', archived_by = ?,"
            " archived_at = ? WHERE id = ?",
            (actor, db.now_iso(), account_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="accounts.archive",
            entity_type="chart_of_account",
            entity_id=account_id,
            detail={"code": row["code"]},
        )
        return account_row(conn, account_id)
