"""Journal reports: trial balance, ledger, summary, unposted, CSV.

The trial balance is the proof the journal balances: total debits
must equal total credits, stated as ``balanced`` rather than
assumed. Account balances are signed by normal balance -- a
liability with a credit balance reads positive, an overdrawn one
negative, never absolute-valued into looking healthy.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from standfast.data_export import render_rows_csv
from standfast.errors import ValidationError
from standfast.files import write_private_file
from standfast.journal import locked_period
from standfast.journal_derive import derive_candidates
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor

JOURNAL_CSV_COLUMNS = (
    "entry_reference",
    "entry_date",
    "source_type",
    "source_key",
    "memo",
    "account_code",
    "account_name",
    "debit_cents",
    "credit_cents",
    "line_memo",
)


def trial_balance(db: Database, *, as_of: date | None = None) -> Row:
    """Per-account debit/credit totals to ``as_of`` (default: all)."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT a.id, a.code, a.name, a.account_type, a.normal_balance,"
            " a.system_key, a.status,"
            " COALESCE(SUM(CASE WHEN e.id IS NOT NULL THEN l.debit_cents END), 0)"
            " AS debit_cents,"
            " COALESCE(SUM(CASE WHEN e.id IS NOT NULL THEN l.credit_cents END), 0)"
            " AS credit_cents"
            " FROM chart_of_accounts a"
            " LEFT JOIN journal_lines l ON l.account_id = a.id"
            " LEFT JOIN journal_entries e ON e.id = l.entry_id"
            "   AND e.entry_date <= ?"
            " GROUP BY a.id ORDER BY a.code, a.id",
            (effective.isoformat(),),
        )
    accounts: list[Row] = []
    for row in rows:
        debit = int(row["debit_cents"])
        credit = int(row["credit_cents"])
        balance = debit - credit if row["normal_balance"] == "debit" else credit - debit
        accounts.append({**row, "balance_cents": balance})
    total_debit = sum(int(row["debit_cents"]) for row in accounts)
    total_credit = sum(int(row["credit_cents"]) for row in accounts)
    return {
        "as_of": effective.isoformat(),
        "accounts": accounts,
        "total_debit_cents": total_debit,
        "total_credit_cents": total_credit,
        "balanced": total_debit == total_credit,
    }


def account_ledger(
    db: Database,
    *,
    account_code: str,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Row:
    """One account's lines in date order with a running balance."""
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError("date-to is before date-from", code="date_range_invalid")
    with db.read() as conn:
        account = fetch_one(
            conn,
            "SELECT * FROM chart_of_accounts WHERE code = ?",
            (account_code.strip().upper(),),
        )
        if account is None:
            raise ValidationError(
                f"account code {account_code!r} does not exist", code="account_not_found"
            )
        clauses = ["l.account_id = ?"]
        params: list[object] = [account["id"]]
        if date_from is not None:
            clauses.append("e.entry_date >= ?")
            params.append(date_from.isoformat())
        if date_to is not None:
            clauses.append("e.entry_date <= ?")
            params.append(date_to.isoformat())
        opening = 0
        if date_from is not None:
            row = fetch_one(
                conn,
                "SELECT COALESCE(SUM(l.debit_cents - l.credit_cents), 0) AS net"
                " FROM journal_lines l JOIN journal_entries e ON e.id = l.entry_id"
                " WHERE l.account_id = ? AND e.entry_date < ?",
                (account["id"], date_from.isoformat()),
            )
            opening = int(row["net"]) if row else 0
            if account["normal_balance"] == "credit":
                opening = -opening
        lines = fetch_all(
            conn,
            "SELECT e.reference AS entry_reference, e.entry_date, e.source_type,"  # noqa: S608
            " e.memo, l.debit_cents, l.credit_cents, l.memo AS line_memo"
            " FROM journal_lines l JOIN journal_entries e ON e.id = l.entry_id"
            f" WHERE {' AND '.join(clauses)} ORDER BY e.entry_date, e.id, l.id",
            tuple(params),
        )
    running = opening
    for line in lines:
        movement = int(line["debit_cents"]) - int(line["credit_cents"])
        if account["normal_balance"] == "credit":
            movement = -movement
        running += movement
        line["balance_cents"] = running
    return {
        "account": account,
        "opening_balance_cents": opening,
        "lines": lines,
        "closing_balance_cents": running,
    }


def journal_summary(db: Database) -> Row:
    """Entry counts and totals by source type and by month."""
    with db.read() as conn:
        by_source = fetch_all(
            conn,
            "SELECT source_type, COUNT(*) AS entries, SUM(total_cents) AS total_cents"
            " FROM journal_entries GROUP BY source_type ORDER BY source_type",
        )
        by_month = fetch_all(
            conn,
            "SELECT substr(entry_date, 1, 7) AS period_month, COUNT(*) AS entries,"
            " SUM(total_cents) AS total_cents FROM journal_entries"
            " GROUP BY period_month ORDER BY period_month",
        )
    return {"by_source": by_source, "by_month": by_month}


def unposted_report(db: Database, *, through_date: date | None = None) -> Row:
    """Derivable candidates not yet posted, by source type.

    Needs the standard chart installed (candidates resolve system
    accounts); without it the refusal names the missing account.
    """
    with db.read() as conn:
        existing = {
            str(row["source_key"])
            for row in fetch_all(conn, "SELECT source_key FROM journal_entries")
        }
        candidates = derive_candidates(conn)
        locked_months = {
            candidate.source_key
            for candidate in candidates
            if locked_period(conn, candidate.entry_date) is not None
        }
    pending: dict[str, int] = {}
    blocked = 0
    for candidate in candidates:
        if candidate.source_key in existing:
            continue
        if through_date is not None and candidate.entry_date > through_date:
            continue
        if sum(line[1] for line in candidate.lines) == 0:
            continue
        if candidate.source_key in locked_months:
            blocked += 1
            continue
        pending[candidate.source_type] = pending.get(candidate.source_type, 0) + 1
    return {
        "through_date": through_date.isoformat() if through_date else None,
        "pending": pending,
        "pending_total": sum(pending.values()),
        "blocked": blocked,
    }


def export_journal_csv(
    db: Database,
    *,
    actor: str,
    path: str | Path,
    date_from: date | None = None,
    date_to: date | None = None,
    overwrite: bool = False,
) -> Row:
    """Journal lines as formula-guarded CSV, atomically 0600, audited."""
    actor = require_actor(actor)
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError("date-to is before date-from", code="date_range_invalid")
    clauses: list[str] = []
    params: list[object] = []
    if date_from is not None:
        clauses.append("e.entry_date >= ?")
        params.append(date_from.isoformat())
    if date_to is not None:
        clauses.append("e.entry_date <= ?")
        params.append(date_to.isoformat())
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT e.reference AS entry_reference, e.entry_date, e.source_type,"  # noqa: S608
            " e.source_key, e.memo, a.code AS account_code, a.name AS account_name,"
            " l.debit_cents, l.credit_cents, l.memo AS line_memo"
            " FROM journal_lines l"
            " JOIN journal_entries e ON e.id = l.entry_id"
            " JOIN chart_of_accounts a ON a.id = l.account_id"
            f"{where} ORDER BY e.entry_date, e.id, l.id",
            tuple(params),
        )
    content = render_rows_csv(JOURNAL_CSV_COLUMNS, rows)
    written = write_private_file(path, content, overwrite=overwrite)
    with db.transaction() as conn:
        db.audit(
            conn,
            actor=actor,
            action="journal.export_csv",
            entity_type="journal",
            entity_id=None,
            detail={"path": str(path), "lines": len(rows)},
        )
    return {**written, "line_count": len(rows)}
