"""Payroll reports: year-to-date, deduction totals, unpaid ageing.

Year-to-date counts paid runs only, by pay date year: money is
year-to-date when it was paid, not when the period fell. Deduction
totals group by the snapshotted code, so a renamed rule still
reports under the code the payslip showed.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all


def _require_year(year: int) -> int:
    if not 2000 <= year <= 2100:
        raise ValidationError(f"year must be 2000-2100: {year}", code="year_invalid")
    return year


def ytd_report(db: Database, *, year: int) -> list[Row]:
    """Per-member paid gross/deductions/net for a pay-date year."""
    _require_year(year)
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT l.member_id, m.name AS member_name,"
            " COUNT(DISTINCT l.pay_run_id) AS pay_runs,"
            " SUM(l.minutes) AS minutes, SUM(l.gross_cents) AS gross_cents,"
            " SUM(l.deductions_cents) AS deductions_cents,"
            " SUM(l.net_cents) AS net_cents"
            " FROM pay_run_lines l"
            " JOIN pay_runs r ON r.id = l.pay_run_id AND r.status = 'paid'"
            " JOIN crew_members m ON m.id = l.member_id"
            " WHERE substr(r.pay_date, 1, 4) = ?"
            " GROUP BY l.member_id ORDER BY m.name, l.member_id",
            (str(year),),
        )


def deduction_totals(
    db: Database, *, date_from: date | None = None, date_to: date | None = None
) -> list[Row]:
    """Paid deduction totals by snapshotted code over a pay-date range."""
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError("date-to is before date-from", code="date_range_invalid")
    clauses = ["r.status = 'paid'"]
    params: list[object] = []
    if date_from is not None:
        clauses.append("r.pay_date >= ?")
        params.append(date_from.isoformat())
    if date_to is not None:
        clauses.append("r.pay_date <= ?")
        params.append(date_to.isoformat())
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT d.code, d.name, COUNT(*) AS lines,"  # noqa: S608
            " SUM(d.amount_cents) AS amount_cents"
            " FROM pay_run_line_deductions d"
            " JOIN pay_run_lines l ON l.id = d.pay_run_line_id"
            " JOIN pay_runs r ON r.id = l.pay_run_id"
            f" WHERE {' AND '.join(clauses)}"
            " GROUP BY d.code, d.name ORDER BY d.code",
            tuple(params),
        )


def unpaid_approved_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Approved timesheets not in any pay run, oldest week first."""
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT t.id AS timesheet_id, t.member_id, m.name AS member_name,"
            " t.week_start,"
            " COALESCE(SUM(e.minutes), 0) AS minutes,"
            " COALESCE(SUM(e.cost_cents), 0) AS gross_cents"
            " FROM timesheets t"
            " JOIN crew_members m ON m.id = t.member_id"
            " LEFT JOIN timesheet_entries e ON e.timesheet_id = t.id"
            " WHERE t.status = 'approved'"
            " AND NOT EXISTS (SELECT 1 FROM pay_run_timesheets prt"
            "                 WHERE prt.timesheet_id = t.id)"
            " GROUP BY t.id ORDER BY t.week_start, m.name, t.id",
        )
    for row in rows:
        week = date.fromisoformat(str(row["week_start"]))
        row["age_days"] = (effective - week).days
    return rows


def pay_run_summary(db: Database) -> Row:
    """Pay runs by status with exact totals."""
    with db.read() as conn:
        by_status = fetch_all(
            conn,
            "SELECT status, COUNT(*) AS runs, SUM(gross_cents) AS gross_cents,"
            " SUM(deductions_cents) AS deductions_cents,"
            " SUM(net_cents) AS net_cents FROM pay_runs"
            " GROUP BY status ORDER BY status",
        )
    return {"by_status": by_status}
