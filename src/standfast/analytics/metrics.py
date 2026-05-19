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

from standfast import __version__
from standfast.analytics.metrics_experiments import dismantle_section, experiments_section
from standfast.analytics.metrics_operations import (
    SectionSpec,
    _by_status,
    _one,
    _section,
    accounting_section,
    budgets_section,
    build_section,
    compliance_section,
    credit_section,
    dispatch_section,
    environment_section,
    erection_section,
    gate_section,
    hire_purchase_section,
    intake_section,
    kits_section,
    kpi_section,
    payroll_section,
    reports_section,
    sites_section,
    tagged_section,
    tenders_section,
    webhooks_section,
)
from standfast.analytics.metrics_yard import (
    approvals_section,
    capacity_section,
    checklists_section,
    competency_section,
    data_quality_section,
    design_library_section,
    disposal_section,
    disputes_section,
    extensions_section,
    fleet_section,
    investigations_section,
    lifecycle_section,
    load_checks_section,
    onboarding_section,
    optimisation_section,
    portal_access_section,
    portal_section,
    programmes_section,
    quality_audits_section,
    requests_section,
    roster_section,
    scaffold_tags_section,
    simulation_section,
    subcontractor_depth_section,
    telematics_section,
    testing_section,
    training_section,
    waivers_section,
    weather_section,
    yard_audits_section,
)
from standfast.audit_analytics import audit_summary
from standfast.inspections import inspection_due
from standfast.invoicing import INVOICE_STATUSES
from standfast.migrations import MIGRATIONS
from standfast.quote_conversion import conversion_report
from standfast.store import Database, Row, fetch_all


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


# Commercial sections share the operations spec machinery: one row
# per section (status table, aggregate query, integer fields), with
# a derive hook only where a field is computed from other counts.
_SECTIONS: dict[str, SectionSpec] = {
    "pricing": SectionSpec(
        "price_lists",
        "SELECT (SELECT COUNT(*) FROM price_list_items) AS items,"
        " (SELECT COUNT(*) FROM duration_discounts) AS duration_discounts,"
        " (SELECT COUNT(*) FROM customers WHERE price_list_id IS NOT NULL)"
        "   AS customers_on_list,"
        " (SELECT COUNT(*) FROM customers WHERE discount_basis_points > 0)"
        "   AS customers_discounted,"
        " (SELECT COUNT(*) FROM price_change_history) AS rate_changes",
    ),
    "notifications": SectionSpec(
        "notifications",
        "SELECT (SELECT COUNT(*) FROM notification_templates WHERE status = 'active')"
        "   AS active_templates,"
        " (SELECT COUNT(*) FROM customers WHERE notifications_opt_out = 1)"
        "   AS customers_opted_out",
    ),
    "labour": SectionSpec(
        "timesheets",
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
        params=lambda as_of: (as_of.isoformat(), as_of.isoformat()),
    ),
    "transfers": SectionSpec(
        "transfer_orders",
        "SELECT COALESCE(SUM(l.quantity - l.received_quantity"
        "   - l.variance_quantity), 0) AS in_transit_units,"
        " COALESCE(SUM(l.variance_quantity), 0) AS variance_units"
        " FROM transfer_order_lines l"
        " JOIN transfer_orders o ON o.id = l.transfer_order_id"
        " WHERE o.status IN ('dispatched', 'part_received', 'received')",
    ),
    "contracts": SectionSpec(
        "contracts",
        "SELECT (SELECT COUNT(*) FROM contracts WHERE status = 'active'"
        "   AND ends_on < ?) AS expired_active,"
        " (SELECT COALESCE(SUM(committed_min_spend_cents), 0) FROM contracts"
        "   WHERE status = 'active') AS committed_min_spend_cents,"
        " (SELECT COALESCE(SUM(rebate_cents), 0) FROM contract_rebate_accruals"
        "   WHERE status = 'accrued') AS rebate_accrued_cents,"
        " (SELECT COALESCE(SUM(rebate_cents), 0) FROM contract_rebate_accruals"
        "   WHERE status = 'credited') AS rebate_credited_cents,"
        " (SELECT COUNT(*) FROM contracts WHERE status = 'active'"
        "   AND ends_on >= ? AND ends_on <= date(?, '+90 days'))"
        "   AS expiring_within_90_days,"
        " (SELECT COUNT(*) FROM hires WHERE contract_id IS NOT NULL"
        "   AND status NOT IN ('draft', 'cancelled')) AS hires_under_contract,"
        " (SELECT COUNT(DISTINCT contract_id) FROM hires"
        "   WHERE contract_id IS NOT NULL"
        "   AND status NOT IN ('draft', 'cancelled')) AS contracts_with_hires",
        params=lambda as_of: (as_of.isoformat(),) * 3,
        derive=lambda conn, row, counts: {
            "call_offs": _section(_by_status(conn, "call_off_orders"))
        },
    ),
    "assets": SectionSpec(
        "assets",
        "SELECT COALESCE(SUM(cost_cents), 0) AS cost_cents,"
        " COALESCE((SELECT SUM(amount_cents) FROM depreciation_entries), 0)"
        "   AS accumulated_cents"
        " FROM assets WHERE status = 'in_service'",
        derive=lambda conn, row, counts: {
            "book_value_cents": int(row["cost_cents"]) - int(row["accumulated_cents"])
        },
    ),
    "designs": SectionSpec(
        "designs",
        "SELECT (SELECT COUNT(*) FROM quotes WHERE design_id IS NOT NULL) AS quoted,"
        " (SELECT COUNT(*) FROM hires WHERE design_id IS NOT NULL) AS hired",
        derive=lambda conn, row, counts: {
            "by_kind": {
                str(kind_row["kind"]): int(kind_row["n"])
                for kind_row in fetch_all(
                    conn, "SELECT kind, COUNT(*) AS n FROM designs GROUP BY kind"
                )
            }
        },
    ),
    "insurance": SectionSpec(
        "insurance_policies",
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
        params=lambda as_of: (as_of.isoformat(),) * 5,
        derive=lambda conn, row, counts: {"claims_by_status": _by_status(conn, "insurance_claims")},
    ),
    "subcontractors": SectionSpec(
        "subcontractors",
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
        params=lambda as_of: (as_of.isoformat(),),
        derive=lambda conn, row, counts: {
            "work_orders_by_status": _by_status(conn, "subcontractor_work_orders"),
            "invoices_by_status": _by_status(conn, "subcontractor_invoices"),
        },
    ),
    "cross_hire": SectionSpec(
        "cross_hire_orders",
        "SELECT COALESCE(SUM(received_quantity - returned_quantity"
        "   - written_off_quantity), 0) AS units_on_hand,"
        " COALESCE(SUM(CASE WHEN period_to < ?"
        "   THEN received_quantity - returned_quantity - written_off_quantity"
        "   ELSE 0 END), 0) AS units_overdue"
        " FROM cross_hire_orders"
        " WHERE status IN ('part_received', 'received', 'part_returned')",
        params=lambda as_of: (as_of.isoformat(),),
    ),
}

_pricing = build_section(_SECTIONS["pricing"])
_notifications = build_section(_SECTIONS["notifications"])
_labour = build_section(_SECTIONS["labour"])
_transfers = build_section(_SECTIONS["transfers"])
_contracts = build_section(_SECTIONS["contracts"])
_assets = build_section(_SECTIONS["assets"])
_designs = build_section(_SECTIONS["designs"])
_insurance = build_section(_SECTIONS["insurance"])
_subcontractors = build_section(_SECTIONS["subcontractors"])
_cross_hire = build_section(_SECTIONS["cross_hire"])


_SECTION_BUILDERS = (
    ("pricing", _pricing),
    ("notifications", _notifications),
    ("labour", _labour),
    ("transfers", _transfers),
    ("contracts", _contracts),
    ("assets", _assets),
    ("designs", _designs),
    ("insurance", _insurance),
    ("subcontractors", _subcontractors),
    ("cross_hire", _cross_hire),
    ("dispatch", dispatch_section),
    ("sites", sites_section),
    ("budgets", budgets_section),
    ("tenders", tenders_section),
    ("kits", kits_section),
    ("tagged_units", tagged_section),
    ("credit", credit_section),
    ("hire_purchase", hire_purchase_section),
    ("environment", environment_section),
    ("gate", gate_section),
    ("intake", intake_section),
    ("kpi", kpi_section),
    ("reports", reports_section),
    ("webhooks", webhooks_section),
    ("training", training_section),
    ("compliance", compliance_section),
    ("accounting", accounting_section),
    ("payroll", payroll_section),
    ("erection", erection_section),
    ("testing", testing_section),
    ("fleet", fleet_section),
    ("requests", requests_section),
    ("simulation", simulation_section),
    ("optimisation", optimisation_section),
    ("checklists", checklists_section),
    ("portal", portal_section),
    ("scaffold_tags", scaffold_tags_section),
    ("capacity", capacity_section),
    ("disputes", disputes_section),
    ("weather", weather_section),
    ("subcontractor_depth", subcontractor_depth_section),
    ("disposal", disposal_section),
    ("quality_audits", quality_audits_section),
    ("onboarding", onboarding_section),
    ("programmes", programmes_section),
    ("waivers", waivers_section),
    ("load_checks", load_checks_section),
    ("investigations", investigations_section),
    ("approvals", approvals_section),
    ("data_quality", data_quality_section),
    ("roster", roster_section),
    ("lifecycle", lifecycle_section),
    ("competency", competency_section),
    ("yard_audits", yard_audits_section),
    ("portal_access", portal_access_section),
    ("telematics", telematics_section),
    ("design_library", design_library_section),
    ("extensions", extensions_section),
    ("experiments", experiments_section),
    ("dismantle", dismantle_section),
)


def collect_metrics(db: Database, *, as_of: date | None = None) -> Row:
    """The full operational snapshot as of a date (default today)."""
    effective = as_of or date.today()
    audit = audit_summary(db, as_of=effective)
    with db.read() as conn:
        schema = _one(conn, "SELECT MAX(version) AS v FROM schema_migrations")
        result: Row = {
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
        }
        for name, builder in _SECTION_BUILDERS:
            result[name] = builder(conn, effective)
        result["audit"] = {
            **_audit(conn, effective),
            "segregation_findings": audit["segregation_findings"],
            "dormant_actors_90d": audit["dormant_actors_90d"],
        }
        return result
