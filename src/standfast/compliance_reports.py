"""Compliance calendar reports: what is due, overdue, and whose.

Reports read the same obligations the lifecycle writes, with the
state derivation shared from :mod:`standfast.compliance`, so the
calendar and the list can never disagree about what "overdue"
means. Counts are set-based; the month view fills empty months
rather than omitting them, because a quiet month is information.
"""

from __future__ import annotations

from datetime import date

from standfast.compliance import list_obligations
from standfast.dates import add_month_starts, month_label
from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all


def compliance_calendar(db: Database, *, as_of: date | None = None) -> Row:
    """Open obligations split overdue / due soon / later, with counts."""
    effective = as_of or date.today()
    rows = list_obligations(db, status="open", as_of=effective)
    overdue = [row for row in rows if row["state"] == "overdue"]
    due_soon = [row for row in rows if row["state"] == "due_soon"]
    later = [row for row in rows if row["state"] == "open"]
    return {
        "as_of": effective.isoformat(),
        "overdue": overdue,
        "due_soon": due_soon,
        "later": later,
        "counts": {
            "overdue": len(overdue),
            "due_soon": len(due_soon),
            "later": len(later),
            "open": len(rows),
        },
    }


def compliance_by_owner(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open/overdue/due-soon counts per owner, worst first."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT owner,"
            " SUM(status = 'open') AS open_count,"
            " SUM(status = 'open' AND due_on < ?) AS overdue_count,"
            " SUM(status = 'open' AND due_on >= ?"
            "     AND due_on <= date(?, '+' || warning_days || ' days'))"
            "     AS due_soon_count,"
            " MIN(CASE WHEN status = 'open' THEN due_on END) AS next_due_on"
            " FROM compliance_obligations GROUP BY owner"
            " HAVING open_count > 0"
            " ORDER BY overdue_count DESC, due_soon_count DESC, owner",
            (effective.isoformat(), effective.isoformat(), effective.isoformat()),
        )
    return rows


def compliance_by_kind(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open/overdue/completed counts per obligation kind."""
    effective = as_of or date.today()
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT kind,"
            " SUM(status = 'open') AS open_count,"
            " SUM(status = 'open' AND due_on < ?) AS overdue_count,"
            " SUM(status = 'completed') AS completed_count,"
            " SUM(status = 'cancelled') AS cancelled_count,"
            " MIN(CASE WHEN status = 'open' THEN due_on END) AS next_due_on"
            " FROM compliance_obligations GROUP BY kind ORDER BY kind",
            (effective.isoformat(),),
        )


def compliance_months(db: Database, *, as_of: date | None = None, months: int = 6) -> list[Row]:
    """Open obligations due per month, empty months filled with zero."""
    if months <= 0 or months > 36:
        raise ValidationError(
            f"months must be between 1 and 36: {months}", code="compliance_months_invalid"
        )
    effective = as_of or date.today()
    start = date(effective.year, effective.month, 1)
    labels = [month_label(add_month_starts(start, offset)) for offset in range(months)]
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT substr(due_on, 1, 7) AS month, COUNT(*) AS due_count"
            " FROM compliance_obligations WHERE status = 'open'"
            " AND due_on >= ? AND due_on < ? GROUP BY month",
            (start.isoformat(), add_month_starts(start, months).isoformat()),
        )
    by_month = {str(row["month"]): int(row["due_count"]) for row in rows}
    overdue = list_obligations(db, status="open", as_of=effective)
    return [
        {
            "month": label,
            "due_count": by_month.get(label, 0),
            "overdue_before_month": sum(1 for row in overdue if str(row["due_on"]) < f"{label}-01"),
        }
        for label in labels
    ]
