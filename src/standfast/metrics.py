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
from datetime import date, timedelta

from standfast import __version__
from standfast.hires import HIRE_STATUSES
from standfast.inspections import inspection_due
from standfast.invoicing import INVOICE_STATUSES
from standfast.migrations import MIGRATIONS
from standfast.quote_conversion import conversion_report
from standfast.receivables import list_invoices
from standfast.store import Database, Row, fetch_all, fetch_one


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


def _inspection_metrics(db: Database, conn: sqlite3.Connection, as_of: date) -> Row:
    due = inspection_due(db, as_of=as_of)
    defects = fetch_one(
        conn,
        "SELECT"
        " COALESCE(SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END), 0) AS open_defects,"
        " COALESCE(SUM(CASE WHEN status = 'open' AND severity = 'critical'"
        "   THEN 1 ELSE 0 END), 0) AS open_critical"
        " FROM inspection_defects",
    )
    assert defects is not None
    return {
        "overdue": sum(1 for row in due if int(row["days_overdue"]) > 0),
        "due_today_or_overdue": len(due),
        "never_inspected_due": sum(1 for row in due if row["never_inspected"]),
        "open_defects": int(defects["open_defects"]),
        "open_critical_defects": int(defects["open_critical"]),
    }


def _invoice_metrics(db: Database, as_of: date) -> Row:
    invoices = list_invoices(db, as_of=as_of)
    by_status = {status: 0 for status in INVOICE_STATUSES}
    for invoice in invoices:
        by_status[str(invoice["status"])] += 1
    issued = [inv for inv in invoices if inv["lifecycle_status"] == "issued"]
    overdue = [inv for inv in issued if inv["is_overdue"]]
    return {
        "by_status": by_status,
        "total": len(invoices),
        "overdue": len(overdue),
        "overdue_balance_cents": sum(int(inv["balance_cents"]) for inv in overdue),
        "revenue_invoiced_cents": sum(int(inv["total_cents"]) for inv in issued),
        "collected_cents": sum(int(inv["paid_cents"]) for inv in issued),
        "credited_cents": sum(int(inv["credited_cents"]) for inv in issued),
        "outstanding_cents": sum(max(int(inv["balance_cents"]), 0) for inv in issued),
    }


def _audit_metrics(conn: sqlite3.Connection, as_of: date) -> Row:
    week_ago = (as_of - timedelta(days=7)).isoformat()
    row = fetch_one(
        conn,
        "SELECT COUNT(*) AS total,"
        " COALESCE(SUM(CASE WHEN substr(created_at, 1, 10) > ? THEN 1 ELSE 0 END), 0)"
        "   AS last_7_days,"
        " COUNT(DISTINCT actor) AS distinct_actors,"
        " MAX(created_at) AS latest_event_at"
        " FROM audit_log",
        (week_ago,),
    )
    assert row is not None
    return {
        "total_events": int(row["total"]),
        "events_last_7_days": int(row["last_7_days"]),
        "distinct_actors": int(row["distinct_actors"]),
        "latest_event_at": row["latest_event_at"],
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
            "inspections": _inspection_metrics(db, conn, effective),
            "invoices": _invoice_metrics(db, effective),
            "audit": _audit_metrics(conn, effective),
        }
        metrics.update(_people_and_fleet_metrics(conn))
    return metrics
