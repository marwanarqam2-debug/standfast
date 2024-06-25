"""Metrics sections for dispatch and site operations.

Split from :mod:`standfast.analytics.metrics` at the operations
seam; the shared status-table registry and section helpers live
here so both modules build sections the same way. Each section is
one spec row -- a status table for the by-status counts, one
aggregate query, and the integer fields it yields -- so adding a
section is adding a row, not another near-identical function.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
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
    "subcontractor_invoices": ("received", "matched", "disputed", "approved", "paid", "rejected"),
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
    "compliance_obligations": ("open", "completed", "cancelled"),
    "journal_periods": ("open", "locked"),
    "pay_runs": ("draft", "approved", "paid", "cancelled"),
    "erection_plans": ("draft", "active", "completed", "cancelled"),
    "test_regimes": ("active", "retired"),
    "vehicle_inspections": ("pass", "fail"),
    "service_requests": ("new", "triaged", "scheduled", "completed", "cancelled", "rejected"),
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


@dataclass(frozen=True)
class _SectionSpec:
    status_table: str | None
    query: str
    int_fields: tuple[str, ...]
    params: Callable[[date], tuple[Any, ...]] = field(default=lambda as_of: ())
    raw_fields: tuple[str, ...] = ()
    status_column: str = "status"
    base_key: str = "by_status"
    # Extra derived fields from (conn, aggregate row, by-status counts).
    derive: Callable[[sqlite3.Connection, Row, dict[str, int]], Row] | None = None


def _tender_extra(conn: sqlite3.Connection, row: Row, counts: dict[str, int]) -> Row:
    decided = counts["won"] + counts["lost"]
    return {
        "win_rate_bp": None
        if decided == 0
        else (counts["won"] * 10000 * 2 + decided) // (2 * decided)
    }


def _credit_extra(conn: sqlite3.Connection, row: Row, counts: dict[str, int]) -> Row:
    bands = {band: 0 for band in ("strong", "good", "watch", "poor", "insufficient_history")}
    for band_row in fetch_all(
        conn,
        "SELECT band, COUNT(*) AS n FROM credit_score_snapshots s"
        " WHERE s.id = (SELECT MAX(s2.id) FROM credit_score_snapshots s2"
        "               WHERE s2.customer_id = s.customer_id)"
        " GROUP BY band",
    ):
        bands[str(band_row["band"])] = int(band_row["n"])
    return {"by_band": bands, "total": sum(bands.values())}


_SPECS: dict[str, _SectionSpec] = {
    "dispatch": _SectionSpec(
        "route_plans",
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
        (
            "routes_today",
            "planned_distance_metres",
            "fuel_cost_cents",
            "fuel_litres_millilitres",
            "unrouted_today",
        ),
        params=lambda as_of: (as_of.isoformat(), as_of.isoformat()),
    ),
    "sites": _SectionSpec(
        "snags",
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
        (
            "inductions_valid",
            "inductions_expired",
            "access_overdue",
            "access_lost",
            "toolbox_talks",
            "weather_lost_minutes",
        ),
        params=lambda as_of: (as_of.isoformat(),) * 4,
    ),
    "budgets": _SectionSpec(
        "budgets",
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
        (
            "active_covering_month",
            "active_revenue_budget_month_cents",
            "active_cost_budget_month_cents",
            "cost_estimates",
        ),
        params=lambda as_of: (as_of.isoformat()[:7],) * 4,
    ),
    "tenders": _SectionSpec(
        "tenders",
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
        (
            "open_value_cents",
            "open_weighted_value_cents",
            "open_overdue",
            "won_value_cents",
            "lost_value_cents",
        ),
        params=lambda as_of: (as_of.isoformat(),),
        derive=_tender_extra,
    ),
    "kits": _SectionSpec(
        "kits",
        "SELECT (SELECT COUNT(*) FROM kit_items) AS kit_items,"
        " (SELECT COALESCE(SUM(kit_quantity), 0) FROM hire_kit_applications)"
        "   AS hire_kits_applied,"
        " (SELECT COALESCE(SUM(kit_quantity), 0) FROM quote_kit_applications)"
        "   AS quote_kits_applied,"
        " (SELECT COUNT(*) FROM kits k WHERE k.status = 'active'"
        "   AND NOT EXISTS (SELECT 1 FROM kit_items ki WHERE ki.kit_id = k.id))"
        "   AS active_empty_kits",
        ("kit_items", "hire_kits_applied", "quote_kits_applied", "active_empty_kits"),
    ),
    "tagged": _SectionSpec(
        "tagged_units",
        "SELECT (SELECT COUNT(*) FROM scan_events) AS scan_events,"
        " (SELECT COUNT(*) FROM tagged_units t JOIN hires h ON h.id = t.hire_id"
        "   WHERE t.status = 'on_hire'"
        "     AND (h.status NOT IN ('reserved', 'on_hire')"
        "          OR h.expected_end_date < ?)) AS missing_units,"
        " (SELECT COUNT(*) FROM tagged_units"
        "   WHERE serial IS NOT NULL AND status != 'retired') AS serialised_units",
        ("scan_events", "missing_units", "serialised_units"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "credit": _SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM credit_score_snapshots) AS snapshots,"
        " (SELECT COUNT(DISTINCT customer_id) FROM credit_score_snapshots)"
        "   AS customers_scored",
        ("snapshots", "customers_scored"),
        derive=_credit_extra,
    ),
    "hire_purchase": _SectionSpec(
        "hp_agreements",
        "SELECT (SELECT COALESCE(SUM(s.amount_cents - s.paid_cents), 0)"
        "   FROM hp_schedule s JOIN hp_agreements a ON a.id = s.agreement_id"
        "   WHERE a.status IN ('active', 'defaulted') AND s.due_on <= ?)"
        "   AS arrears_cents,"
        " (SELECT COALESCE(SUM(l.quantity), 0) FROM hp_lines l"
        "   JOIN hp_agreements a ON a.id = l.agreement_id"
        "   WHERE a.status IN ('active', 'defaulted')) AS units_committed",
        ("arrears_cents", "units_committed"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "environment": _SectionSpec(
        "waste_consignments",
        "SELECT (SELECT COUNT(*) FROM waste_streams WHERE status = 'active')"
        "   AS active_streams,"
        " (SELECT COALESCE(SUM(weight_grams), 0) FROM waste_consignments"
        "   WHERE status = 'recorded') AS total_weight_grams,"
        " (SELECT COALESCE(SUM(weight_grams), 0) FROM waste_consignments"
        "   WHERE status = 'recorded'"
        "   AND destination_type IN ('recycling', 'reuse')) AS diverted_weight_grams",
        ("active_streams", "total_weight_grams", "diverted_weight_grams"),
    ),
    "gate": _SectionSpec(
        "gate_movements",
        "SELECT (SELECT COUNT(*) FROM gate_movements WHERE exited_at IS NULL)"
        "   AS on_site,"
        " (SELECT COUNT(*) FROM gate_movements"
        "   WHERE substr(entered_at, 1, 10) = ?) AS movements_today",
        ("on_site", "movements_today"),
        params=lambda as_of: (as_of.isoformat(),),
        status_column="kind",
        base_key="by_kind",
    ),
    "intake": _SectionSpec(
        "intake_orders",
        "SELECT (SELECT COUNT(*) FROM intake_batches) AS batches,"
        " (SELECT COUNT(*) FROM intake_orders WHERE status = 'pending'"
        "   AND substr(created_at, 1, 10) < date(?, '-7 days')) AS pending_over_7_days",
        ("batches", "pending_over_7_days"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "kpi": _SectionSpec(
        None,
        "SELECT (SELECT COUNT(*) FROM kpi_snapshots) AS snapshots,"
        " (SELECT MAX(as_of) FROM kpi_snapshots) AS latest_as_of,"
        " (SELECT COUNT(*) FROM kpi_thresholds) AS thresholds",
        ("snapshots", "thresholds"),
        raw_fields=("latest_as_of",),
    ),
    "reports": _SectionSpec(
        "report_definitions",
        "SELECT (SELECT COUNT(*) FROM audit_log WHERE action = 'report.run') AS runs",
        ("runs",),
    ),
    "webhooks": _SectionSpec(
        "webhook_events",
        "SELECT (SELECT COUNT(*) FROM webhook_subscriptions WHERE status = 'active')"
        "   AS active_subscriptions,"
        " (SELECT COUNT(*) FROM webhook_events WHERE status = 'queued'"
        "   AND next_attempt_at <= ?) AS due_events,"
        " (SELECT COUNT(*) FROM webhook_attempts) AS attempts",
        ("active_subscriptions", "due_events", "attempts"),
        params=lambda as_of: (as_of.isoformat() + "T23:59:59+00:00",),
    ),
    "compliance": _SectionSpec(
        "compliance_obligations",
        "SELECT (SELECT COUNT(*) FROM compliance_obligations"
        "   WHERE status = 'open' AND due_on < ?) AS overdue,"
        " (SELECT COUNT(*) FROM compliance_obligations"
        "   WHERE status = 'open' AND due_on >= ?"
        "   AND due_on <= date(?, '+' || warning_days || ' days')) AS due_soon,"
        " (SELECT COUNT(*) FROM compliance_obligations"
        "   WHERE status = 'open' AND source_type = 'derived') AS derived_open,"
        " (SELECT MIN(due_on) FROM compliance_obligations"
        "   WHERE status = 'open') AS next_due_on",
        ("overdue", "due_soon", "derived_open"),
        params=lambda as_of: (as_of.isoformat(),) * 3,
        raw_fields=("next_due_on",),
    ),
    "accounting": _SectionSpec(
        "journal_periods",
        "SELECT (SELECT COUNT(*) FROM chart_of_accounts WHERE status = 'active')"
        "   AS active_accounts,"
        " (SELECT COUNT(*) FROM journal_entries) AS journal_entries,"
        " (SELECT COALESCE(SUM(total_cents), 0) FROM journal_entries)"
        "   AS journal_total_cents,"
        " (SELECT MAX(entry_date) FROM journal_entries) AS latest_entry_date",
        ("active_accounts", "journal_entries", "journal_total_cents"),
        raw_fields=("latest_entry_date",),
    ),
    "payroll": _SectionSpec(
        "pay_runs",
        "SELECT (SELECT COUNT(*) FROM deduction_rules WHERE status = 'active')"
        "   AS active_deduction_rules,"
        " (SELECT COALESCE(SUM(net_cents), 0) FROM pay_runs"
        "   WHERE status IN ('draft', 'approved')) AS unpaid_net_cents,"
        " (SELECT COALESCE(SUM(net_cents), 0) FROM pay_runs"
        "   WHERE status = 'paid' AND substr(pay_date, 1, 4) = substr(?, 1, 4))"
        "   AS paid_net_year_cents,"
        " (SELECT COUNT(*) FROM timesheets t WHERE t.status = 'approved'"
        "   AND NOT EXISTS (SELECT 1 FROM pay_run_timesheets prt"
        "     WHERE prt.timesheet_id = t.id)) AS approved_unpaid_timesheets",
        (
            "active_deduction_rules",
            "unpaid_net_cents",
            "paid_net_year_cents",
            "approved_unpaid_timesheets",
        ),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "erection": _SectionSpec(
        "erection_plans",
        "SELECT (SELECT COUNT(*) FROM erection_steps s"
        "   JOIN erection_plans p ON p.id = s.plan_id"
        "   WHERE p.status = 'active'"
        "   AND s.status IN ('pending', 'in_progress')"
        "   AND s.planned_end < ?) AS overdue_steps,"
        " (SELECT COUNT(*) FROM erection_steps s"
        "   JOIN erection_plans p ON p.id = s.plan_id"
        "   WHERE p.status = 'active' AND s.hold_point = 1"
        "   AND s.status IN ('pending', 'in_progress'))"
        "   AS outstanding_hold_points,"
        " (SELECT COUNT(*) FROM erection_steps WHERE status = 'completed')"
        "   AS completed_steps",
        ("overdue_steps", "outstanding_hold_points", "completed_steps"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "testing": _SectionSpec(
        "test_regimes",
        "SELECT (SELECT COUNT(*) FROM component_tests) AS batch_tests,"
        " (SELECT COALESCE(SUM(quantity_tested), 0) FROM component_tests)"
        "   AS units_tested,"
        " (SELECT COALESCE(SUM(quantity_failed), 0) FROM component_tests)"
        "   AS units_failed,"
        " (SELECT COALESCE(SUM(stock_quarantined), 0) FROM components)"
        "   AS units_quarantined,"
        " (SELECT COUNT(*) FROM component_tests WHERE tested_on >= ?)"
        "   AS tests_last_30_days",
        (
            "batch_tests",
            "units_tested",
            "units_failed",
            "units_quarantined",
            "tests_last_30_days",
        ),
        params=lambda as_of: ((as_of - timedelta(days=29)).isoformat(),),
    ),
    "fleet": _SectionSpec(
        "vehicle_inspections",
        "SELECT (SELECT COUNT(*) FROM vehicle_defects WHERE status = 'open')"
        "   AS open_defects,"
        " (SELECT COUNT(*) FROM vehicle_defects WHERE status = 'open'"
        "   AND severity = 'critical') AS open_critical_defects,"
        " (SELECT COUNT(DISTINCT vehicle_id) FROM vehicle_defects"
        "   WHERE status = 'open' AND severity = 'critical')"
        "   AS vehicles_out_of_service,"
        " (SELECT COUNT(*) FROM driver_licences WHERE status = 'active')"
        "   AS licences_active,"
        " (SELECT COUNT(*) FROM driver_licences WHERE status = 'active'"
        "   AND expires_on >= ? AND expires_on <= ?) AS licences_expiring_90_days,"
        " (SELECT COUNT(*) FROM vehicle_inspections WHERE inspected_on >= ?)"
        "   AS inspections_last_7_days",
        (
            "open_defects",
            "open_critical_defects",
            "vehicles_out_of_service",
            "licences_active",
            "licences_expiring_90_days",
            "inspections_last_7_days",
        ),
        params=lambda as_of: (
            as_of.isoformat(),
            (as_of + timedelta(days=90)).isoformat(),
            (as_of - timedelta(days=6)).isoformat(),
        ),
        status_column="result",
        base_key="by_result",
    ),
    "requests": _SectionSpec(
        "service_requests",
        "SELECT (SELECT COUNT(*) FROM service_requests"
        "   WHERE status IN ('new', 'triaged', 'scheduled')) AS open_requests,"
        " (SELECT COUNT(*) FROM service_requests"
        "   WHERE status IN ('new', 'triaged', 'scheduled')"
        "   AND sla_due_on < ?) AS sla_breached_open,"
        " (SELECT COUNT(*) FROM service_requests WHERE status = 'completed'"
        "   AND completed_on <= sla_due_on) AS sla_met,"
        " (SELECT COUNT(*) FROM service_requests WHERE status = 'completed'"
        "   AND completed_on > sla_due_on) AS sla_missed,"
        " (SELECT COUNT(*) FROM service_requests"
        "   WHERE status IN ('new', 'triaged', 'scheduled')"
        "   AND priority = 'urgent') AS open_urgent",
        ("open_requests", "sla_breached_open", "sla_met", "sla_missed", "open_urgent"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
    "training": _SectionSpec(
        "training_bookings",
        "SELECT (SELECT COUNT(*) FROM training_courses WHERE status = 'active')"
        "   AS active_courses,"
        " (SELECT COUNT(*) FROM training_sessions WHERE status = 'scheduled'"
        "   AND starts_on >= ?) AS upcoming_sessions,"
        " (SELECT COUNT(*) FROM training_bookings WHERE status = 'waitlisted')"
        "   AS waitlisted",
        ("active_courses", "upcoming_sessions", "waitlisted"),
        params=lambda as_of: (as_of.isoformat(),),
    ),
}


SectionSpec = _SectionSpec


def build_section(spec: _SectionSpec) -> Callable[[sqlite3.Connection, date], Row]:
    """Build a metrics section callable from one spec row."""

    def section(conn: sqlite3.Connection, as_of: date) -> Row:
        row = _one(conn, spec.query, spec.params(as_of))
        counts = (
            _by_status(conn, spec.status_table, column=spec.status_column)
            if spec.status_table is not None
            else {}
        )
        result: Row = {}
        if spec.status_table is not None:
            result[spec.base_key] = counts
            if spec.base_key == "by_status":
                result["total"] = sum(counts.values())
        for field_name in spec.int_fields:
            result[field_name] = int(row[field_name])
        for field_name in spec.raw_fields:
            result[field_name] = row[field_name]
        if spec.derive is not None:
            result.update(spec.derive(conn, row, counts))
        return result

    return section


def _make_section(name: str) -> Callable[[sqlite3.Connection, date], Row]:
    section = build_section(_SPECS[name])
    section.__name__ = f"{name}_section"
    return section


dispatch_section = _make_section("dispatch")
sites_section = _make_section("sites")
budgets_section = _make_section("budgets")
tenders_section = _make_section("tenders")
kits_section = _make_section("kits")
tagged_section = _make_section("tagged")
credit_section = _make_section("credit")
hire_purchase_section = _make_section("hire_purchase")
environment_section = _make_section("environment")
gate_section = _make_section("gate")
intake_section = _make_section("intake")
kpi_section = _make_section("kpi")
reports_section = _make_section("reports")
webhooks_section = _make_section("webhooks")
training_section = _make_section("training")
compliance_section = _make_section("compliance")
accounting_section = _make_section("accounting")
payroll_section = _make_section("payroll")
erection_section = _make_section("erection")
testing_section = _make_section("testing")
fleet_section = _make_section("fleet")
requests_section = _make_section("requests")
