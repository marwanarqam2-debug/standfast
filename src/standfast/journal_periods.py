"""Journal periods: locking a month against backdated posting.

Locking is a deliberate close: the locker names a reason, and
unlocking needs a different actor than the locker (the person who
closed the month does not quietly reopen it) plus its own reason.
Both transitions are audited; the period row keeps the latest
lock/unlock pair so ``list`` answers who closed what, when.
"""

from __future__ import annotations

import re

from standfast.errors import StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_text

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _clean_month(period_month: str) -> str:
    cleaned = period_month.strip()
    if not _MONTH.match(cleaned):
        raise ValidationError(
            f"period month must be YYYY-MM: {period_month!r}",
            code="journal_period_invalid",
        )
    return cleaned


def list_periods(db: Database) -> list[Row]:
    """Every period ever locked/unlocked, plus entry months open."""
    with db.read() as conn:
        periods = fetch_all(conn, "SELECT * FROM journal_periods ORDER BY period_month")
        known = {str(row["period_month"]) for row in periods}
        entry_months = fetch_all(
            conn,
            "SELECT DISTINCT substr(entry_date, 1, 7) AS period_month,"
            " COUNT(*) AS entries FROM journal_entries"
            " GROUP BY period_month ORDER BY period_month",
        )
    counts = {str(row["period_month"]): int(row["entries"]) for row in entry_months}
    for row in periods:
        row["entries"] = counts.get(str(row["period_month"]), 0)
    for month, entries in counts.items():
        if month not in known:
            periods.append({"period_month": month, "status": "open", "entries": entries})
    periods.sort(key=lambda row: str(row["period_month"]))
    return periods


def lock_period(db: Database, *, actor: str, period_month: str, reason: str) -> Row:
    actor = require_actor(actor)
    month = _clean_month(period_month)
    clean_reason = require_text(reason, field="lock reason")
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT * FROM journal_periods WHERE period_month = ?", (month,))
        if existing is not None and existing["status"] == "locked":
            raise StateError(
                f"journal period {month} is already locked", code="journal_period_locked"
            )
        if existing is None:
            conn.execute(
                "INSERT INTO journal_periods (period_month, status, locked_by,"
                " locked_at, lock_reason, created_by, created_at)"
                " VALUES (?, 'locked', ?, ?, ?, ?, ?)",
                (month, actor, db.now_iso(), clean_reason, actor, db.now_iso()),
            )
        else:
            conn.execute(
                "UPDATE journal_periods SET status = 'locked', locked_by = ?,"
                " locked_at = ?, lock_reason = ? WHERE period_month = ?",
                (actor, db.now_iso(), clean_reason, month),
            )
        db.audit(
            conn,
            actor=actor,
            action="journal.period_lock",
            entity_type="journal_period",
            entity_id=None,
            detail={"period_month": month, "reason": clean_reason},
        )
        row = fetch_one(conn, "SELECT * FROM journal_periods WHERE period_month = ?", (month,))
        assert row is not None
        return row


def unlock_period(db: Database, *, actor: str, period_month: str, reason: str) -> Row:
    actor = require_actor(actor)
    month = _clean_month(period_month)
    clean_reason = require_text(reason, field="unlock reason")
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT * FROM journal_periods WHERE period_month = ?", (month,))
        if existing is None or existing["status"] != "locked":
            raise StateError(
                f"journal period {month} is not locked", code="journal_period_not_locked"
            )
        if existing["locked_by"] == actor:
            raise StateError(
                f"journal period {month} was locked by {actor}; a different actor must unlock it",
                code="journal_period_unlock_segregation",
            )
        conn.execute(
            "UPDATE journal_periods SET status = 'open', locked_by = NULL,"
            " locked_at = NULL, lock_reason = NULL, unlocked_by = ?,"
            " unlocked_at = ?, unlock_reason = ? WHERE period_month = ?",
            (actor, db.now_iso(), clean_reason, month),
        )
        db.audit(
            conn,
            actor=actor,
            action="journal.period_unlock",
            entity_type="journal_period",
            entity_id=None,
            detail={"period_month": month, "reason": clean_reason},
        )
        row = fetch_one(conn, "SELECT * FROM journal_periods WHERE period_month = ?", (month,))
        assert row is not None
        return row
