"""Journal core: balanced posting, manual entries, reading back.

One posting path for derived and manual entries alike: lines are
validated (known active account, one-sided, positive), debits must
equal credits exactly, the entry date must not fall in a locked
period, and the ``source_key`` uniqueness is what makes derivation
idempotent. Nothing here edits or deletes a posted entry -- a
correction is a new entry, so the journal is its own audit trail
on top of the audit log.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.accounts import account_row
from standfast.errors import StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import require_actor, require_text

SOURCE_TYPES = (
    "invoice",
    "invoice_void",
    "payment",
    "credit_note",
    "hp_agreement",
    "hp_payment",
    "hp_settlement",
    "depreciation",
    "pay_run",
    "manual",
)

# (account_id, debit_cents, credit_cents, memo)
JournalLine = tuple[int, int, int, str | None]


def period_month(entry_date: date) -> str:
    return entry_date.isoformat()[:7]


def locked_period(conn: sqlite3.Connection, entry_date: date) -> Row | None:
    return fetch_one(
        conn,
        "SELECT * FROM journal_periods WHERE period_month = ? AND status = 'locked'",
        (period_month(entry_date),),
    )


def require_period_open(conn: sqlite3.Connection, entry_date: date) -> None:
    locked = locked_period(conn, entry_date)
    if locked is not None:
        raise StateError(
            f"journal period {locked['period_month']} is locked"
            f" (by {locked['locked_by']}); unlock it before posting"
            f" entries dated {entry_date.isoformat()}",
            code="journal_period_locked",
        )


def post_entry(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    entry_date: date,
    source_type: str,
    source_id: int | None,
    source_key: str,
    memo: str,
    lines: list[JournalLine],
) -> int:
    """Post one balanced entry inside the caller's transaction."""
    clean_lines = [line for line in lines if line[1] > 0 or line[2] > 0]
    if len(clean_lines) < 2:
        raise ValidationError(
            "a journal entry needs at least two non-zero lines",
            code="journal_lines_too_few",
        )
    for account_id, debit, credit, _memo in clean_lines:
        if debit < 0 or credit < 0 or (debit > 0) == (credit > 0):
            raise ValidationError(
                "each journal line must be one-sided and positive",
                code="journal_line_invalid",
            )
        account = account_row(conn, account_id)
        if account["status"] != "active":
            raise StateError(
                f"account {account['code']} is archived and cannot be posted to",
                code="journal_account_archived",
            )
    total_debit = sum(line[1] for line in clean_lines)
    total_credit = sum(line[2] for line in clean_lines)
    if total_debit != total_credit:
        raise ValidationError(
            f"journal entry does not balance: debits {total_debit} cents"
            f" != credits {total_credit} cents",
            code="journal_unbalanced",
        )
    require_period_open(conn, entry_date)
    cursor = conn.execute(
        "INSERT INTO journal_entries (reference, entry_date, source_type,"
        " source_id, source_key, memo, total_cents, created_by, created_at)"
        " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            entry_date.isoformat(),
            source_type,
            source_id,
            source_key,
            require_text(memo, field="journal memo"),
            total_debit,
            actor,
            db.now_iso(),
        ),
    )
    entry_id = int(cursor.lastrowid or 0)
    assign_reference(conn, "journal_entries", entry_id, "JRN")
    for account_id, debit, credit, line_memo in clean_lines:
        conn.execute(
            "INSERT INTO journal_lines (entry_id, account_id, debit_cents,"
            " credit_cents, memo) VALUES (?, ?, ?, ?, ?)",
            (entry_id, account_id, debit, credit, line_memo),
        )
    return entry_id


def entry_row(conn: sqlite3.Connection, entry_id: int) -> Row:
    row = require_row(
        conn,
        "SELECT * FROM journal_entries WHERE id = ?",
        (entry_id,),
        f"journal entry {entry_id} does not exist",
        code="journal_entry_not_found",
    )
    row["lines"] = fetch_all(
        conn,
        "SELECT l.*, a.code AS account_code, a.name AS account_name"
        " FROM journal_lines l JOIN chart_of_accounts a ON a.id = l.account_id"
        " WHERE l.entry_id = ? ORDER BY l.id",
        (entry_id,),
    )
    return row


def get_entry(db: Database, entry_id: int) -> Row:
    with db.read() as conn:
        return entry_row(conn, entry_id)


def list_entries(
    db: Database,
    *,
    source_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if source_type is not None:
        if source_type not in SOURCE_TYPES:
            raise ValidationError(
                f"source type must be one of {', '.join(SOURCE_TYPES)}: {source_type!r}",
                code="journal_source_invalid",
            )
        clauses.append("source_type = ?")
        params.append(source_type)
    if date_from is not None:
        clauses.append("entry_date >= ?")
        params.append(date_from.isoformat())
    if date_to is not None:
        clauses.append("entry_date <= ?")
        params.append(date_to.isoformat())
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError("date-to is before date-from", code="date_range_invalid")
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            f"SELECT * FROM journal_entries{where}"  # noqa: S608
            " ORDER BY entry_date, id",
            tuple(params),
        )


def parse_manual_line(spec: str) -> tuple[str, str, int]:
    """Parse ``CODE:debit:12345`` / ``CODE:credit:12345`` (cents)."""
    parts = spec.strip().split(":")
    if len(parts) != 3 or parts[1].lower() not in ("debit", "credit"):
        raise ValidationError(
            f"journal line must be CODE:debit:CENTS or CODE:credit:CENTS: {spec!r}",
            code="journal_line_spec_invalid",
        )
    try:
        cents = int(parts[2])
    except ValueError:
        raise ValidationError(
            f"journal line amount must be whole cents: {spec!r}",
            code="journal_line_spec_invalid",
        ) from None
    if cents <= 0:
        raise ValidationError(
            f"journal line amount must be positive cents: {spec!r}",
            code="journal_line_spec_invalid",
        )
    return parts[0].strip().upper(), parts[1].lower(), cents


def add_manual_entry(
    db: Database,
    *,
    actor: str,
    entry_date: date,
    memo: str,
    lines: list[str],
) -> Row:
    """Post a manual balanced entry from ``CODE:side:cents`` lines."""
    actor = require_actor(actor)
    parsed = [parse_manual_line(spec) for spec in lines]
    with db.transaction() as conn:
        journal_lines: list[JournalLine] = []
        for code, side, cents in parsed:
            account = fetch_one(conn, "SELECT * FROM chart_of_accounts WHERE code = ?", (code,))
            if account is None:
                raise ValidationError(
                    f"account code {code} does not exist", code="account_not_found"
                )
            journal_lines.append(
                (
                    int(account["id"]),
                    cents if side == "debit" else 0,
                    cents if side == "credit" else 0,
                    None,
                )
            )
        count = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM journal_entries WHERE source_type = 'manual'",
        )
        source_key = f"manual:{int(count['n']) + 1 if count else 1}"
        entry_id = post_entry(
            conn,
            db,
            actor=actor,
            entry_date=entry_date,
            source_type="manual",
            source_id=None,
            source_key=source_key,
            memo=memo,
            lines=journal_lines,
        )
        db.audit(
            conn,
            actor=actor,
            action="journal.manual_entry",
            entity_type="journal_entry",
            entity_id=entry_id,
            detail={"entry_date": entry_date.isoformat(), "lines": len(journal_lines)},
        )
        return entry_row(conn, entry_id)
