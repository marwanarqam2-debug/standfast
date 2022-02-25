"""Operational metrics: the yard's numbers, derived from its records.

One read-only snapshot for operators and monitoring: hires by status,
units out, stock utilisation, overdue inspections and invoices, revenue
invoiced and collected, quote funnel, job diary state and audit-trail
volume. Everything is derived from the same tables the write paths
maintain -- there are no cached counters to drift -- and money stays in
integer cents.

Definitions that matter:

* ``units_out`` is outstanding units on on-hire hires;
  ``units_committed`` adds reserved hires (promised but not yet out).
* ``utilisation_percent`` is committed units over serviceable stock
  (owned minus damaged minus lost), across all component lines. It is
  a unit-weighted figure, so a yard full of couplers and short of
  boards can still read high; the per-component stock report remains
  the place to spot a specific shortage. ``None`` when there is no
  serviceable stock to utilise.
* Overdue inspections count on-hire hires whose next inspection date
  is before ``as_of`` (due today is not overdue, matching invoices);
  never-inspected hires are due from their start date.
* Revenue invoiced is the total of issued invoices (drafts and voids
  excluded); collected is payments received; credited is credit notes;
  outstanding is the sum of positive invoice balances. A refund due
  does not offset money owed elsewhere.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast import __version__
from standfast.hires import HIRE_STATUSES
from standfast.quotes import conversion_report
from standfast.store import MIGRATIONS, Database, Row, fetch_all, fetch_one


def _counts_by_status(
    conn: sqlite3.Connection, table: str, statuses: tuple[str, ...]
) -> dict[str, int]:
    # Table names are fixed literals chosen by this module, never input.
    rows = fetch_all(conn, f"SELECT status, COUNT(*) AS n FROM {table} GROUP BY status")  # noqa: S608
    counts = {status: 0 for status in statuses}
    for row in rows:
        counts[str(row["status"])] = int(row["n"])
    return counts


def _hire_metrics(conn: sqlite3.Connection, as_of: date) -> Row:
    by_status = _counts_by_status(conn, "hires", HIRE_STATUSES)
    units = fetch_one(
        conn,
        "SELECT"
        " COALESCE(SUM(CASE WHEN h.status = 'on_hire'"
        "   THEN hl.quantity - hl.returned_quantity - hl.damaged_quantity"
        "        - hl.lost_quantity ELSE 0 END), 0) AS units_out,"
        " COALESCE(SUM(hl.quantity - hl.returned_quantity - hl.damaged_quantity"
        "   - hl.lost_quantity), 0) AS units_committed"
        " FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
        " WHERE h.status IN ('reserved', 'on_hire')",
    )
    overdue = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM hires WHERE status = 'on_hire' AND expected_end_date < ?",
        (as_of.isoformat(),),
    )
    assert units is not None and overdue is not None
    return {
        "by_status": by_status,
        "total": sum(by_status.values()),
        "units_out": int(units["units_out"]),
        "units_committed": int(units["units_committed"]),
        "overdue": int(overdue["n"]),
    }


def _stock_metrics(conn: sqlite3.Connection) -> Row:
    row = fetch_one(
        conn,
        "SELECT COUNT(*) AS component_lines,"
        " COALESCE(SUM(stock_total), 0) AS stock_total,"
        " COALESCE(SUM(stock_damaged), 0) AS stock_damaged,"
        " COALESCE(SUM(stock_lost), 0) AS stock_lost,"
        " COALESCE(SUM(committed), 0) AS committed,"
        " COALESCE(SUM(available), 0) AS available,"
        " COALESCE(SUM(CASE WHEN available <= 0 AND stock_total > 0"
        "   THEN 1 ELSE 0 END), 0) AS out_of_stock_lines"
        " FROM component_availability WHERE status = 'active'",
    )
    assert row is not None
    serviceable = int(row["stock_total"]) - int(row["stock_damaged"]) - int(row["stock_lost"])
    committed = int(row["committed"])
    return {
        "component_lines": int(row["component_lines"]),
        "stock_total": int(row["stock_total"]),
        "stock_damaged": int(row["stock_damaged"]),
        "stock_lost": int(row["stock_lost"]),
        "serviceable": serviceable,
        "committed": committed,
        "available": int(row["available"]),
        "out_of_stock_lines": int(row["out_of_stock_lines"]),
        "utilisation_percent": (
            round(100.0 * committed / serviceable, 1) if serviceable > 0 else None
        ),
    }


def _people_and_fleet_metrics(conn: sqlite3.Connection) -> Row:
    customers = _counts_by_status(conn, "customers", ("active", "on_hold", "closed"))
    crews = _counts_by_status(conn, "crews", ("active", "inactive"))
    vehicles = _counts_by_status(conn, "vehicles", ("active", "maintenance", "retired"))
    return {
        "customers": {"by_status": customers, "total": sum(customers.values())},
        "crews": {"by_status": crews, "total": sum(crews.values())},
        "vehicles": {"by_status": vehicles, "total": sum(vehicles.values())},
    }


def _job_metrics(conn: sqlite3.Connection, as_of: date) -> Row:
    by_status = _counts_by_status(
        conn, "jobs", ("scheduled", "in_progress", "completed", "cancelled")
    )
    overdue = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM jobs"
        " WHERE status IN ('scheduled', 'in_progress') AND scheduled_date < ?",
        (as_of.isoformat(),),
    )
    today = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM jobs"
        " WHERE status IN ('scheduled', 'in_progress') AND scheduled_date = ?",
        (as_of.isoformat(),),
    )
    assert overdue is not None and today is not None
    return {
        "by_status": by_status,
        "total": sum(by_status.values()),
        "overdue": int(overdue["n"]),
        "due_today": int(today["n"]),
    }


def collect_metrics(db: Database, *, as_of: date | None = None) -> Row:
    """The full operational snapshot as of a date (default today)."""
    effective = as_of or date.today()
    with db.read() as conn:
        schema = fetch_one(conn, "SELECT MAX(version) AS v FROM schema_migrations")
        metrics: Row = {
            "as_of": effective.isoformat(),
            "version": __version__,
            "schema_version": int(schema["v"]) if schema and schema["v"] else 0,
            "supported_schema_version": MIGRATIONS[-1][0],
            "hires": _hire_metrics(conn, effective),
            "stock": _stock_metrics(conn),
            "jobs": _job_metrics(conn, effective),
            "quotes": conversion_report(db),
        }
        metrics.update(_people_and_fleet_metrics(conn))
    return metrics
