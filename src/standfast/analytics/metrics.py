"""Operational metrics: the yard's numbers, derived from its records.

One read-only snapshot for operators and monitoring. Rewritten
set-based when reporting consolidated into :mod:`standfast.analytics`:
every section is one aggregate query (the previous implementation
loaded every invoice into Python to count statuses), money stays in
integer cents, and there are no cached counters to drift.

Definitions that matter:

* ``units_out`` is outstanding units on on-hire hires;
  ``units_committed`` adds reserved hires (promised but not yet out).
* ``utilisation_percent`` is committed units over serviceable stock
  (owned minus damaged minus lost), unit-weighted across component
  lines; ``None`` when there is no serviceable stock to utilise.
* Overdue inspections count on-hire hires whose next inspection date
  is before ``as_of`` (due today is not overdue, matching invoices);
  never-inspected hires are due from their start date.
* Revenue invoiced is issued invoices only (drafts/voids excluded);
  outstanding is the sum of positive balances -- a refund due does
  not offset money owed elsewhere.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

from standfast import __version__
from standfast.hires import HIRE_STATUSES
from standfast.inspections import inspection_due
from standfast.invoicing import INVOICE_STATUSES
from standfast.migrations import MIGRATIONS
from standfast.quote_conversion import conversion_report
from standfast.store import Database, Row, fetch_all, fetch_one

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


def _hires(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT"
        " COALESCE(SUM(CASE WHEN h.status = 'on_hire'"
        "   THEN hl.quantity - hl.returned_quantity - hl.damaged_quantity"
        "        - hl.lost_quantity ELSE 0 END), 0) AS units_out,"
        " COALESCE(SUM(hl.quantity - hl.returned_quantity - hl.damaged_quantity"
        "   - hl.lost_quantity), 0) AS units_committed,"
        " (SELECT COUNT(*) FROM hires WHERE status = 'on_hire' AND expected_end_date < ?)"
        "   AS overdue"
        " FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
        " WHERE h.status IN ('reserved', 'on_hire')",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "hires"),
        units_out=int(row["units_out"]),
        units_committed=int(row["units_committed"]),
        overdue=int(row["overdue"]),
    )


def _stock(conn: sqlite3.Connection) -> Row:
    row = _one(
        conn,
        "SELECT COUNT(*) AS component_lines,"
        " COALESCE(SUM(stock_total), 0) AS stock_total,"
        " COALESCE(SUM(stock_damaged), 0) AS stock_damaged,"
        " COALESCE(SUM(stock_lost), 0) AS stock_lost,"
        " COALESCE(SUM(committed), 0) AS committed,"
        " COALESCE(SUM(available), 0) AS available,"
        " COALESCE(SUM(CASE WHEN available <= 0 AND stock_total > 0 THEN 1 ELSE 0 END), 0)"
        "   AS out_of_stock_lines"
        " FROM component_availability WHERE status = 'active'",
    )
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
        "utilisation_percent": round(100.0 * committed / serviceable, 1) if serviceable else None,
    }


def _jobs(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT"
        " COALESCE(SUM(CASE WHEN scheduled_date < ? THEN 1 ELSE 0 END), 0) AS overdue,"
        " COALESCE(SUM(CASE WHEN scheduled_date = ? THEN 1 ELSE 0 END), 0) AS due_today"
        " FROM jobs WHERE status IN ('scheduled', 'in_progress')",
        (as_of.isoformat(), as_of.isoformat()),
    )
    return _section(
        _by_status(conn, "jobs"), overdue=int(row["overdue"]), due_today=int(row["due_today"])
    )


def _inspections(db: Database, conn: sqlite3.Connection, as_of: date) -> Row:
    due = inspection_due(db, as_of=as_of)
    row = _one(
        conn,
        "SELECT COALESCE(SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END), 0) AS open_defects,"
        " COALESCE(SUM(CASE WHEN status = 'open' AND severity = 'critical'"
        "   THEN 1 ELSE 0 END), 0) AS open_critical FROM inspection_defects",
    )
    return {
        "overdue": sum(1 for item in due if int(item["days_overdue"]) > 0),
        "due_today_or_overdue": len(due),
        "never_inspected_due": sum(1 for item in due if item["never_inspected"]),
        "open_defects": int(row["open_defects"]),
        "open_critical_defects": int(row["open_critical"]),
    }


def _invoices(conn: sqlite3.Connection, as_of: date) -> Row:
    rows = fetch_all(
        conn,
        "WITH settled AS ("
        " SELECT i.*, "
        "  (SELECT COALESCE(SUM(amount_cents), 0) FROM payments p WHERE p.invoice_id = i.id)"
        "    AS paid,"
        "  (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes cn"
        "    WHERE cn.invoice_id = i.id) AS credited"
        " FROM invoices i),"
        " derived AS ("
        "  SELECT *, CASE WHEN status = 'void' THEN 0"
        "    ELSE total_cents - paid - credited END AS balance FROM settled)"
        # Derived status mirrors invoicing.enrich_invoice: draft/void
        # keep their lifecycle, settled is paid, part-settled is
        # part_paid, and overdue overrides the rest.
        " SELECT CASE"
        "   WHEN status IN ('draft', 'void') THEN status"
        "   WHEN status = 'issued' AND balance > 0 AND due_on < ? THEN 'overdue'"
        "   WHEN balance <= 0 THEN 'paid'"
        "   WHEN paid + credited > 0 THEN 'part_paid'"
        "   ELSE 'issued' END AS derived_status, COUNT(*) AS n,"
        "  COALESCE(SUM(CASE WHEN status = 'issued' THEN total_cents ELSE 0 END), 0) AS invoiced,"
        "  COALESCE(SUM(CASE WHEN status = 'issued' THEN paid ELSE 0 END), 0) AS collected,"
        "  COALESCE(SUM(CASE WHEN status = 'issued' THEN credited ELSE 0 END), 0) AS credited_sum,"
        "  COALESCE(SUM(CASE WHEN status = 'issued' AND balance > 0 THEN balance ELSE 0 END), 0)"
        "    AS outstanding,"
        "  COALESCE(SUM(CASE WHEN status = 'issued' AND balance > 0 AND due_on < ?"
        "    THEN balance ELSE 0 END), 0) AS overdue_balance"
        " FROM derived GROUP BY derived_status",
        (as_of.isoformat(), as_of.isoformat()),
    )
    by_status = {status: 0 for status in INVOICE_STATUSES}
    totals = {
        "invoiced": 0,
        "collected": 0,
        "credited_sum": 0,
        "outstanding": 0,
        "overdue_balance": 0,
    }
    for row in rows:
        by_status[str(row["derived_status"])] = int(row["n"])
        for key in totals:
            totals[key] += int(row[key])
    return {
        "by_status": by_status,
        "total": sum(by_status.values()),
        "overdue": by_status["overdue"],
        "overdue_balance_cents": totals["overdue_balance"],
        "revenue_invoiced_cents": totals["invoiced"],
        "collected_cents": totals["collected"],
        "credited_cents": totals["credited_sum"],
        "outstanding_cents": totals["outstanding"],
    }


def _audit(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT COUNT(*) AS total,"
        " COALESCE(SUM(CASE WHEN substr(created_at, 1, 10) > ? THEN 1 ELSE 0 END), 0)"
        "   AS last_7_days,"
        " COUNT(DISTINCT actor) AS distinct_actors, MAX(created_at) AS latest"
        " FROM audit_log",
        ((as_of - timedelta(days=7)).isoformat(),),
    )
    return {
        "total_events": int(row["total"]),
        "events_last_7_days": int(row["last_7_days"]),
        "distinct_actors": int(row["distinct_actors"]),
        "latest_event_at": row["latest"],
    }


def _pricing(conn: sqlite3.Connection) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM price_list_items) AS items,"
        " (SELECT COUNT(*) FROM duration_discounts) AS duration_discounts,"
        " (SELECT COUNT(*) FROM customers WHERE price_list_id IS NOT NULL)"
        "   AS customers_on_list,"
        " (SELECT COUNT(*) FROM customers WHERE discount_basis_points > 0)"
        "   AS customers_discounted,"
        " (SELECT COUNT(*) FROM price_change_history) AS rate_changes",
    )
    return _section(
        _by_status(conn, "price_lists"),
        items=int(row["items"]),
        duration_discounts=int(row["duration_discounts"]),
        customers_on_list=int(row["customers_on_list"]),
        customers_discounted=int(row["customers_discounted"]),
        rate_changes=int(row["rate_changes"]),
    )


def _notifications(conn: sqlite3.Connection) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM notification_templates WHERE status = 'active')"
        "   AS active_templates,"
        " (SELECT COUNT(*) FROM customers WHERE notifications_opt_out = 1)"
        "   AS customers_opted_out",
    )
    return _section(
        _by_status(conn, "notifications"),
        active_templates=int(row["active_templates"]),
        customers_opted_out=int(row["customers_opted_out"]),
    )


def _labour(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM crew_members WHERE hourly_rate_cents > 0)"
        "   AS members_with_rate,"
        " (SELECT COUNT(*) FROM leave_records WHERE status = 'approved'"
        "   AND starts_on <= ? AND ? <= ends_on) AS members_on_leave_today,"
        " (SELECT COALESCE(SUM(e.cost_cents), 0) FROM timesheet_entries e"
        "   JOIN timesheets t ON t.id = e.timesheet_id"
        "   WHERE t.status IN ('approved', 'paid')) AS approved_cost_cents,"
        " (SELECT COALESCE(SUM(e.minutes), 0) FROM timesheet_entries e"
        "   JOIN timesheets t ON t.id = e.timesheet_id"
        "   WHERE t.status IN ('approved', 'paid')) AS approved_minutes",
        (as_of.isoformat(), as_of.isoformat()),
    )
    return _section(
        _by_status(conn, "timesheets"),
        members_with_rate=int(row["members_with_rate"]),
        members_on_leave_today=int(row["members_on_leave_today"]),
        approved_minutes=int(row["approved_minutes"]),
        approved_cost_cents=int(row["approved_cost_cents"]),
    )


def _transfers(conn: sqlite3.Connection) -> Row:
    row = _one(
        conn,
        "SELECT COALESCE(SUM(l.quantity - l.received_quantity"
        "   - l.variance_quantity), 0) AS in_transit_units,"
        " COALESCE(SUM(l.variance_quantity), 0) AS variance_units"
        " FROM transfer_order_lines l"
        " JOIN transfer_orders o ON o.id = l.transfer_order_id"
        " WHERE o.status IN ('dispatched', 'part_received', 'received')",
    )
    return _section(
        _by_status(conn, "transfer_orders"),
        in_transit_units=int(row["in_transit_units"]),
        variance_units=int(row["variance_units"]),
    )


def _contracts(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM contracts WHERE status = 'active'"
        "   AND ends_on < ?) AS expired_active,"
        " (SELECT COALESCE(SUM(committed_min_spend_cents), 0) FROM contracts"
        "   WHERE status = 'active') AS committed_min_spend_cents,"
        " (SELECT COALESCE(SUM(rebate_cents), 0) FROM contract_rebate_accruals"
        "   WHERE status = 'accrued') AS rebate_accrued_cents,"
        " (SELECT COALESCE(SUM(rebate_cents), 0) FROM contract_rebate_accruals"
        "   WHERE status = 'credited') AS rebate_credited_cents",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "contracts"),
        expired_active=int(row["expired_active"]),
        committed_min_spend_cents=int(row["committed_min_spend_cents"]),
        rebate_accrued_cents=int(row["rebate_accrued_cents"]),
        rebate_credited_cents=int(row["rebate_credited_cents"]),
        call_offs=_section(_by_status(conn, "call_off_orders")),
    )


def _assets(conn: sqlite3.Connection) -> Row:
    row = _one(
        conn,
        "SELECT COALESCE(SUM(cost_cents), 0) AS cost_cents,"
        " COALESCE((SELECT SUM(amount_cents) FROM depreciation_entries), 0)"
        "   AS accumulated_cents"
        " FROM assets WHERE status = 'in_service'",
    )
    cost, accumulated = int(row["cost_cents"]), int(row["accumulated_cents"])
    return _section(
        _by_status(conn, "assets"),
        cost_cents=cost,
        accumulated_cents=accumulated,
        book_value_cents=cost - accumulated,
    )


def _designs(conn: sqlite3.Connection) -> Row:
    by_kind = {
        str(row["kind"]): int(row["n"])
        for row in fetch_all(conn, "SELECT kind, COUNT(*) AS n FROM designs GROUP BY kind")
    }
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM quotes WHERE design_id IS NOT NULL) AS quoted,"
        " (SELECT COUNT(*) FROM hires WHERE design_id IS NOT NULL) AS hired",
    )
    return _section(
        _by_status(conn, "designs"),
        by_kind=by_kind,
        quoted=int(row["quoted"]),
        hired=int(row["hired"]),
    )


def _insurance(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM insurance_policies WHERE status = 'active'"
        "   AND valid_from <= ? AND valid_to >= ?) AS policies_in_force,"
        " (SELECT COUNT(DISTINCT p.kind) FROM insurance_policies p"
        "   WHERE p.status = 'active' AND p.valid_to < ? AND NOT EXISTS ("
        "     SELECT 1 FROM insurance_policies q WHERE q.kind = p.kind"
        "     AND q.status = 'active' AND q.valid_from <= ? AND q.valid_to >= ?)"
        " ) AS kinds_lapsed,"
        " (SELECT COALESCE(SUM(amount_claimed_cents), 0) FROM insurance_claims"
        "   WHERE status IN ('notified', 'assessed')) AS open_claimed_cents,"
        " (SELECT COALESCE(SUM(amount_settled_cents), 0) FROM insurance_claims"
        "   WHERE status IN ('settled', 'closed')) AS settled_cents",
        (as_of.isoformat(),) * 5,
    )
    return _section(
        _by_status(conn, "insurance_policies"),
        claims_by_status=_by_status(conn, "insurance_claims"),
        policies_in_force=int(row["policies_in_force"]),
        kinds_lapsed=int(row["kinds_lapsed"]),
        open_claimed_cents=int(row["open_claimed_cents"]),
        settled_cents=int(row["settled_cents"]),
    )


def _subcontractors(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT (SELECT COUNT(*) FROM subcontractors WHERE status = 'active'"
        "   AND (insurance_expires_on IS NULL OR insurance_expires_on < ?))"
        "   AS insurance_not_current,"
        " (SELECT COALESCE(SUM(agreed_price_cents), 0)"
        "   FROM subcontractor_work_orders"
        "   WHERE status IN ('issued', 'in_progress')) AS open_committed_cents,"
        " (SELECT COALESCE(SUM(amount_cents), 0) FROM subcontractor_invoices"
        "   WHERE status = 'approved') AS approved_unpaid_cents,"
        " (SELECT COALESCE(SUM(amount_cents), 0) FROM subcontractor_invoices"
        "   WHERE status = 'disputed') AS disputed_cents",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "subcontractors"),
        work_orders_by_status=_by_status(conn, "subcontractor_work_orders"),
        invoices_by_status=_by_status(conn, "subcontractor_invoices"),
        insurance_not_current=int(row["insurance_not_current"]),
        open_committed_cents=int(row["open_committed_cents"]),
        approved_unpaid_cents=int(row["approved_unpaid_cents"]),
        disputed_cents=int(row["disputed_cents"]),
    )


def _cross_hire(conn: sqlite3.Connection, as_of: date) -> Row:
    row = _one(
        conn,
        "SELECT COALESCE(SUM(received_quantity - returned_quantity"
        "   - written_off_quantity), 0) AS units_on_hand,"
        " COALESCE(SUM(CASE WHEN period_to < ?"
        "   THEN received_quantity - returned_quantity - written_off_quantity"
        "   ELSE 0 END), 0) AS units_overdue"
        " FROM cross_hire_orders"
        " WHERE status IN ('part_received', 'received', 'part_returned')",
        (as_of.isoformat(),),
    )
    return _section(
        _by_status(conn, "cross_hire_orders"),
        units_on_hand=int(row["units_on_hand"]),
        units_overdue=int(row["units_overdue"]),
    )


def _dispatch(conn: sqlite3.Connection, as_of: date) -> Row:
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


def _sites(conn: sqlite3.Connection, as_of: date) -> Row:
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


def collect_metrics(db: Database, *, as_of: date | None = None) -> Row:
    """The full operational snapshot as of a date (default today)."""
    effective = as_of or date.today()
    with db.read() as conn:
        schema = _one(conn, "SELECT MAX(version) AS v FROM schema_migrations")
        return {
            "as_of": effective.isoformat(),
            "version": __version__,
            "schema_version": int(schema["v"]) if schema["v"] else 0,
            "supported_schema_version": MIGRATIONS[-1][0],
            "hires": _hires(conn, effective),
            "stock": _stock(conn),
            "customers": _section(_by_status(conn, "customers")),
            "crews": _section(_by_status(conn, "crews")),
            "vehicles": _section(_by_status(conn, "vehicles")),
            "jobs": _jobs(conn, effective),
            "quotes": conversion_report(db),
            "inspections": _inspections(db, conn, effective),
            "invoices": _invoices(conn, effective),
            "pricing": _pricing(conn),
            "notifications": _notifications(conn),
            "labour": _labour(conn, effective),
            "transfers": _transfers(conn),
            "contracts": _contracts(conn, effective),
            "assets": _assets(conn),
            "designs": _designs(conn),
            "insurance": _insurance(conn, effective),
            "subcontractors": _subcontractors(conn, effective),
            "cross_hire": _cross_hire(conn, effective),
            "dispatch": _dispatch(conn, effective),
            "sites": _sites(conn, effective),
            "audit": _audit(conn, effective),
        }
