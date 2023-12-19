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
    "budgets": ("draft", "active", "closed"),
    "tenders": ("draft", "submitted", "won", "lost", "withdrawn"),
    "kits": ("active", "retired"),
    "tagged_units": ("in_yard", "on_hire", "damaged", "lost", "retired"),
    "hp_agreements": (
        "draft",
        "active",
        "completed",
        "settled",
        "defaulted",
        "repossessed",
        "cancelled",
    ),
    "waste_consignments": ("recorded", "void"),
    "gate_movements": ("vehicle", "visitor"),
    "intake_orders": ("pending", "accepted", "rejected", "duplicate", "invalid"),
    "report_definitions": ("active", "archived"),
    "webhook_events": ("queued", "delivered", "dead", "cancelled"),
    "training_bookings": ("booked", "waitlisted", "cancelled", "attended", "no_show"),
}


def _one(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> Row:
    row = fetch_one(conn, sql, params)
    assert row is not None  # aggregate without GROUP BY always returns a row
    return row


def _by_status(conn: sqlite3.Connection, table: str, *, column: str = "status") -> dict[str, int]:
    # Table/column are fixed literals from the registry above.
    counts = {status: 0 for status in _STATUS_TABLES[table]}
    query = f"SELECT {column} AS bucket, COUNT(*) AS n FROM {table} GROUP BY {column}"  # noqa: S608
    for row in fetch_all(conn, query):
        counts[str(row["bucket"])] = int(row["n"])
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


def budgets_section(conn: sqlite3.Connection, as_of: date) -> Row:
    month = as_of.isoformat()[:7]
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM budgets WHERE status = 'active'"
        "   AND start_month <= ?"
        "   AND strftime('%Y-%m', start_month || '-01',"
        "       '+' || (months - 1) || ' months') >= ?) AS active_covering_month,"
        " (SELECT COALESCE(SUM(amount_cents), 0) FROM budget_lines bl"
        "   JOIN budgets b ON b.id = bl.budget_id"
        "   WHERE b.status = 'active' AND bl.month = ?"
        "   AND bl.category IN ('hire_revenue', 'transport_revenue', 'other_revenue'))"
        "   AS active_revenue_budget_month_cents,"
        " (SELECT COALESCE(SUM(amount_cents), 0) FROM budget_lines bl"
        "   JOIN budgets b ON b.id = bl.budget_id"
        "   WHERE b.status = 'active' AND bl.month = ?"
        "   AND bl.category NOT IN ('hire_revenue', 'transport_revenue', 'other_revenue'))"
        "   AS active_cost_budget_month_cents,"
        " (SELECT COUNT(*) FROM job_cost_estimates) AS cost_estimates",
        (month, month, month, month),
    )
    return _section(
        _by_status(conn, "budgets"),
        active_covering_month=int(row["active_covering_month"]),
        active_revenue_budget_month_cents=int(row["active_revenue_budget_month_cents"]),
        active_cost_budget_month_cents=int(row["active_cost_budget_month_cents"]),
        cost_estimates=int(row["cost_estimates"]),
    )


def tenders_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT COALESCE(SUM(CASE WHEN status IN ('draft', 'submitted')"
        "   THEN estimated_value_cents ELSE 0 END), 0) AS open_value_cents,"
        " COALESCE(SUM(CASE WHEN status IN ('draft', 'submitted')"
        "   THEN (estimated_value_cents * win_probability_bp + 5000) / 10000"
        "   ELSE 0 END), 0) AS open_weighted_value_cents,"
        " COALESCE(SUM(CASE WHEN status IN ('draft', 'submitted')"
        "   AND deadline_date < ? THEN 1 ELSE 0 END), 0) AS open_overdue,"
        " COALESCE(SUM(CASE WHEN status = 'won' THEN estimated_value_cents"
        "   ELSE 0 END), 0) AS won_value_cents,"
        " COALESCE(SUM(CASE WHEN status = 'lost' THEN estimated_value_cents"
        "   ELSE 0 END), 0) AS lost_value_cents"
        " FROM tenders",
        (as_of.isoformat(),),
    )
    counts = _by_status(conn, "tenders")
    decided = counts["won"] + counts["lost"]
    return _section(
        counts,
        open_value_cents=int(row["open_value_cents"]),
        open_weighted_value_cents=int(row["open_weighted_value_cents"]),
        open_overdue=int(row["open_overdue"]),
        won_value_cents=int(row["won_value_cents"]),
        lost_value_cents=int(row["lost_value_cents"]),
        win_rate_bp=None
        if decided == 0
        else (counts["won"] * 10000 * 2 + decided) // (2 * decided),
    )


def kits_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM kit_items) AS kit_items,"
        " (SELECT COALESCE(SUM(kit_quantity), 0) FROM hire_kit_applications)"
        "   AS hire_kit_applications,"
        " (SELECT COALESCE(SUM(kit_quantity), 0) FROM quote_kit_applications)"
        "   AS quote_kit_applications,"
        " (SELECT COUNT(*) FROM kits k WHERE k.status = 'active'"
        "   AND NOT EXISTS (SELECT 1 FROM kit_items ki WHERE ki.kit_id = k.id))"
        "   AS active_empty_kits",
    )
    return _section(
        _by_status(conn, "kits"),
        kit_items=int(row["kit_items"]),
        hire_kits_applied=int(row["hire_kit_applications"]),
        quote_kits_applied=int(row["quote_kit_applications"]),
        active_empty_kits=int(row["active_empty_kits"]),
    )


def tagged_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM scan_events) AS scan_events,"
        " (SELECT COUNT(*) FROM tagged_units t JOIN hires h ON h.id = t.hire_id"
        "   WHERE t.status = 'on_hire'"
        "     AND (h.status NOT IN ('reserved', 'on_hire')"
        "          OR h.expected_end_date < ?)) AS missing_units,"
        " (SELECT COUNT(*) FROM tagged_units"
        "   WHERE serial IS NOT NULL AND status != 'retired') AS serialised_units",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "tagged_units"),
        scan_events=int(row["scan_events"]),
        missing_units=int(row["missing_units"]),
        serialised_units=int(row["serialised_units"]),
    )


def credit_section(conn: sqlite3.Connection, as_of: date) -> Row:
    bands = {band: 0 for band in ("strong", "good", "watch", "poor", "insufficient_history")}
    for row in fetch_all(
        conn,
        "SELECT band, COUNT(*) AS n FROM credit_score_snapshots s"
        " WHERE s.id = (SELECT MAX(s2.id) FROM credit_score_snapshots s2"
        "               WHERE s2.customer_id = s.customer_id)"
        " GROUP BY band",
    ):
        bands[str(row["band"])] = int(row["n"])
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM credit_score_snapshots) AS snapshots,"
        " (SELECT COUNT(DISTINCT customer_id) FROM credit_score_snapshots)"
        "   AS customers_scored",
    )
    return {
        "by_band": bands,
        "total": sum(bands.values()),
        "snapshots": int(row["snapshots"]),
        "customers_scored": int(row["customers_scored"]),
    }


def hire_purchase_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COALESCE(SUM(s.amount_cents - s.paid_cents), 0)"
        "   FROM hp_schedule s JOIN hp_agreements a ON a.id = s.agreement_id"
        "   WHERE a.status IN ('active', 'defaulted') AND s.due_on <= ?)"
        "   AS arrears_cents,"
        " (SELECT COALESCE(SUM(l.quantity), 0) FROM hp_lines l"
        "   JOIN hp_agreements a ON a.id = l.agreement_id"
        "   WHERE a.status IN ('active', 'defaulted')) AS units_committed",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "hp_agreements"),
        arrears_cents=int(row["arrears_cents"]),
        units_committed=int(row["units_committed"]),
    )


def environment_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM waste_streams WHERE status = 'active')"
        "   AS active_streams,"
        " (SELECT COALESCE(SUM(weight_grams), 0) FROM waste_consignments"
        "   WHERE status = 'recorded') AS total_weight_grams,"
        " (SELECT COALESCE(SUM(weight_grams), 0) FROM waste_consignments"
        "   WHERE status = 'recorded'"
        "   AND destination_type IN ('recycling', 'reuse')) AS diverted_weight_grams",
    )
    return _section(
        _by_status(conn, "waste_consignments"),
        active_streams=int(row["active_streams"]),
        total_weight_grams=int(row["total_weight_grams"]),
        diverted_weight_grams=int(row["diverted_weight_grams"]),
    )


def gate_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM gate_movements WHERE exited_at IS NULL)"
        "   AS on_site,"
        " (SELECT COUNT(*) FROM gate_movements"
        "   WHERE substr(entered_at, 1, 10) = ?) AS movements_today",
        (as_of.isoformat(),),
    )
    return {
        "by_kind": _by_status(conn, "gate_movements", column="kind"),
        "on_site": int(row["on_site"]),
        "movements_today": int(row["movements_today"]),
    }


def intake_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM intake_batches) AS batches,"
        " (SELECT COUNT(*) FROM intake_orders WHERE status = 'pending'"
        "   AND substr(created_at, 1, 10) < date(?, '-7 days')) AS pending_over_7_days",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "intake_orders"),
        batches=int(row["batches"]),
        pending_over_7_days=int(row["pending_over_7_days"]),
    )


def kpi_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM kpi_snapshots) AS snapshots,"
        " (SELECT MAX(as_of) FROM kpi_snapshots) AS latest_as_of,"
        " (SELECT COUNT(*) FROM kpi_thresholds) AS thresholds",
    )
    return {
        "snapshots": int(row["snapshots"]),
        "latest_as_of": row["latest_as_of"],
        "thresholds": int(row["thresholds"]),
    }


def reports_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM audit_log WHERE action = 'report.run') AS runs",
    )
    return _section(_by_status(conn, "report_definitions"), runs=int(row["runs"]))


def webhooks_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM webhook_subscriptions WHERE status = 'active')"
        "   AS active_subscriptions,"
        " (SELECT COUNT(*) FROM webhook_events WHERE status = 'queued'"
        "   AND next_attempt_at <= ?) AS due_events,"
        " (SELECT COUNT(*) FROM webhook_attempts) AS attempts",
        (as_of.isoformat() + "T23:59:59+00:00",),
    )
    return _section(
        _by_status(conn, "webhook_events"),
        active_subscriptions=int(row["active_subscriptions"]),
        due_events=int(row["due_events"]),
        attempts=int(row["attempts"]),
    )


def training_section(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM training_courses WHERE status = 'active')"
        "   AS active_courses,"
        " (SELECT COUNT(*) FROM training_sessions WHERE status = 'scheduled'"
        "   AND starts_on >= ?) AS upcoming_sessions,"
        " (SELECT COUNT(*) FROM training_bookings WHERE status = 'waitlisted')"
        "   AS waitlisted",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "training_bookings"),
        active_courses=int(row["active_courses"]),
        upcoming_sessions=int(row["upcoming_sessions"]),
        waitlisted=int(row["waitlisted"]),
    )
