"""Metrics sections for dispatch and site operations.

Split from :mod:`standfast.analytics.metrics` at the operations
seam; the shared status-table registry and section helpers live
here so both modules build sections the same way.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from standfast.hires import HIRE_STATUSES
from standfast.store import Row, fetch_all, fetch_one

# Fixed literal table names chosen by this module, never input.
_STATUS_TABLES: dict[str, tuple[str, ...]] = {
    "hires": HIRE_STATUSES,
    "customers": ("active", "on_hold", "closed"),
    "crews": ("active", "inactive"),
    "vehicles": ("active", "maintenance", "retired"),
    "jobs": ("scheduled", "in_progress", "completed", "cancelled"),
    "timesheets": ("draft", "submitted", "approved", "rejected", "paid"),
    "transfer_orders": ("draft", "dispatched", "part_received", "received", "cancelled"),
    "price_lists": ("draft", "active", "archived"),
    "notifications": ("queued", "rendered", "sent", "cancelled"),
    "contracts": ("draft", "active", "terminated"),
    "call_off_orders": ("draft", "placed", "fulfilled", "cancelled"),
    "assets": ("in_service", "disposed"),
    "designs": ("draft", "final", "superseded"),
    "insurance_policies": ("active", "cancelled"),
    "insurance_claims": ("notified", "assessed", "settled", "rejected", "closed"),
    "subcontractors": ("active", "suspended"),
    "subcontractor_work_orders": ("issued", "in_progress", "completed", "cancelled"),
    "subcontractor_invoices": (
        "received",
        "matched",
        "disputed",
        "approved",
        "paid",
        "rejected",
    ),
    "cross_hire_orders": (
        "ordered",
        "part_received",
        "received",
        "part_returned",
        "returned",
        "cancelled",
    ),
    "route_plans": ("draft", "confirmed", "completed", "cancelled"),
    "snags": ("open", "in_progress", "rectified", "verified", "rejected"),
}


def _one(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> Row:
    row = fetch_one(conn, sql, params)
    assert row is not None  # aggregate without GROUP BY always returns a row
    return row


def _by_status(conn: sqlite3.Connection, table: str) -> dict[str, int]:
    counts = {status: 0 for status in _STATUS_TABLES[table]}
    for row in fetch_all(conn, f"SELECT status, COUNT(*) AS n FROM {table} GROUP BY status"):  # noqa: S608
        counts[str(row["status"])] = int(row["n"])
    return counts


def _section(counts: dict[str, int], **extra: Any) -> Row:
    return {"by_status": counts, "total": sum(counts.values()), **extra}


def dispatch_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM route_plans WHERE plan_date = ?"
        "   AND status IN ('confirmed', 'completed')) AS routes_today,"
        " (SELECT COALESCE(SUM(total_distance_metres), 0) FROM route_plans"
        "   WHERE status IN ('confirmed', 'completed')) AS planned_distance_metres,"
        " (SELECT COALESCE(SUM(cost_cents), 0) FROM fuel_logs) AS fuel_cost_cents,"
        " (SELECT COALESCE(SUM(litres_millilitres), 0) FROM fuel_logs)"
        "   AS fuel_litres_millilitres,"
        " (SELECT COUNT(*) FROM deliveries d WHERE d.scheduled_date = ?"
        "   AND d.status IN ('planned', 'loaded')"
        "   AND NOT EXISTS (SELECT 1 FROM route_stops s"
        "     WHERE s.delivery_id = d.id)) AS unrouted_today",
        (as_of.isoformat(), as_of.isoformat()),
    )
    return _section(
        _by_status(conn, "route_plans"),
        routes_today=int(row["routes_today"]),
        planned_distance_metres=int(row["planned_distance_metres"]),
        fuel_cost_cents=int(row["fuel_cost_cents"]),
        fuel_litres_millilitres=int(row["fuel_litres_millilitres"]),
        unrouted_today=int(row["unrouted_today"]),
    )


def sites_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM site_inductions WHERE revoked_on IS NULL"
        "   AND inducted_on <= ? AND expires_on >= ?) AS inductions_valid,"
        " (SELECT COUNT(*) FROM site_inductions WHERE revoked_on IS NULL"
        "   AND expires_on < ?) AS inductions_expired,"
        " (SELECT COUNT(*) FROM site_access_items WHERE holder_member_id IS NOT NULL"
        "   AND returned_on IS NULL AND lost_on IS NULL"
        "   AND due_back_on IS NOT NULL AND due_back_on < ?) AS access_overdue,"
        " (SELECT COUNT(*) FROM site_access_items WHERE lost_on IS NOT NULL)"
        "   AS access_lost,"
        " (SELECT COUNT(*) FROM toolbox_talks) AS toolbox_talks,"
        " (SELECT COALESCE(SUM(lost_minutes), 0) FROM weather_delays)"
        "   AS weather_lost_minutes",
        (as_of.isoformat(),) * 4,
    )
    return _section(
        _by_status(conn, "snags"),
        inductions_valid=int(row["inductions_valid"]),
        inductions_expired=int(row["inductions_expired"]),
        access_overdue=int(row["access_overdue"]),
        access_lost=int(row["access_lost"]),
        toolbox_talks=int(row["toolbox_talks"]),
        weather_lost_minutes=int(row["weather_lost_minutes"]),
    )
