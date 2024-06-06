"""Component testing reports: due, overdue, quarantine, pass rates.

Due state is derived, never stored: for each component and each
governing regime, the last batch test of that kind (from either
pool -- a retest is still a test) plus the regime interval is the
next due date. A component never tested under a governing regime
is due immediately and says so, rather than inventing a date.
Sample coverage compares units tested since the last due boundary
against the regime's sample share of the yard pool, in exact
basis points with the denominator stated.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.components import CATEGORIES
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.testing import applicable_regimes, next_due
from standfast.validate import choice_or_none, require_sku


def _due_rows(db: Database, *, as_of: date, sku: str | None) -> list[Row]:
    rows: list[Row] = []
    with db.read() as conn:
        components = fetch_all(
            conn,
            "SELECT * FROM component_availability WHERE status = 'active'"
            " AND (? IS NULL OR sku = ?) ORDER BY sku",
            (sku, sku),
        )
        for component in components:
            for regime in applicable_regimes(conn, component):
                last = fetch_one(
                    conn,
                    "SELECT MAX(tested_on) AS last_on, COUNT(*) AS batches,"
                    " COALESCE(SUM(quantity_tested), 0) AS units_tested,"
                    " COALESCE(SUM(quantity_failed), 0) AS units_failed"
                    " FROM component_tests WHERE component_id = ? AND kind = ?",
                    (component["id"], regime["kind"]),
                )
                assert last is not None
                last_on = date.fromisoformat(str(last["last_on"])) if last["last_on"] else None
                due = next_due(last_on, int(regime["interval_days"]))
                yard_pool = int(component["owned_available"]) + int(component["stock_quarantined"])
                required_sample = -(-yard_pool * int(regime["sample_bp"]) // 10000)
                if due is None:
                    state = "never_tested"
                    days_overdue: int | None = None
                elif due < as_of:
                    state = "overdue"
                    days_overdue = (as_of - due).days
                elif due <= as_of + timedelta(days=30):
                    state = "due_soon"
                    days_overdue = 0
                else:
                    state = "current"
                    days_overdue = 0
                rows.append(
                    {
                        "sku": component["sku"],
                        "component_name": component["name"],
                        "category": component["category"],
                        "regime_code": regime["code"],
                        "kind": regime["kind"],
                        "method": regime["method"],
                        "interval_days": int(regime["interval_days"]),
                        "sample_bp": int(regime["sample_bp"]),
                        "last_tested_on": last_on.isoformat() if last_on else None,
                        "next_due_on": due.isoformat() if due else None,
                        "state": state,
                        "days_overdue": days_overdue,
                        "batches": int(last["batches"]),
                        "units_tested": int(last["units_tested"]),
                        "units_failed": int(last["units_failed"]),
                        "yard_pool": yard_pool,
                        "required_sample_units": required_sample,
                        "stock_quarantined": int(component["stock_quarantined"]),
                    }
                )
    order = {"never_tested": 0, "overdue": 1, "due_soon": 2, "current": 3}
    rows.sort(key=lambda row: (order[str(row["state"])], str(row["next_due_on"] or ""), row["sku"]))
    return rows


def testing_due_report(
    db: Database, *, as_of: date | None = None, sku: str | None = None
) -> list[Row]:
    """Every governed component/regime pair with its due state."""
    return _due_rows(db, as_of=as_of or date.today(), sku=require_sku(sku) if sku else None)


def testing_overdue_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Only never-tested and overdue pairs, worst first."""
    return [
        row
        for row in _due_rows(db, as_of=as_of or date.today(), sku=None)
        if row["state"] in ("never_tested", "overdue")
    ]


def quarantine_report(db: Database) -> list[Row]:
    """Components holding quarantined units, with the latest failure."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.sku, c.name AS component_name, c.category,"
            " c.stock_quarantined, c.stock_total,"
            " (SELECT MAX(t.tested_on) FROM component_tests t"
            "   WHERE t.component_id = c.id AND t.quantity_failed > 0)"
            "   AS last_failure_on,"
            " (SELECT COALESCE(SUM(t.quantity_failed), 0) FROM component_tests t"
            "   WHERE t.component_id = c.id) AS lifetime_failures"
            " FROM components c WHERE c.stock_quarantined > 0 ORDER BY c.sku",
        )
    for row in rows:
        row["stock_quarantined"] = int(row["stock_quarantined"])
        row["stock_total"] = int(row["stock_total"])
        row["lifetime_failures"] = int(row["lifetime_failures"])
        row["quarantined_bp_of_owned"] = (
            row["stock_quarantined"] * 10000 // row["stock_total"] if row["stock_total"] else None
        )
    return rows


def testing_summary_report(db: Database, *, category: str | None = None) -> list[Row]:
    """Pass/fail totals per component kind, exact basis points."""
    clean_category = choice_or_none(category, CATEGORIES, field="category")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.category, t.kind, COUNT(*) AS batches,"
            " SUM(t.quantity_tested) AS units_tested,"
            " SUM(t.quantity_passed) AS units_passed,"
            " SUM(t.quantity_failed) AS units_failed,"
            " COUNT(DISTINCT t.component_id) AS components"
            " FROM component_tests t JOIN components c ON c.id = t.component_id"
            " WHERE (? IS NULL OR c.category = ?)"
            " GROUP BY c.category, t.kind ORDER BY c.category, t.kind",
            (clean_category, clean_category),
        )
    for row in rows:
        for key in ("batches", "units_tested", "units_passed", "units_failed", "components"):
            row[key] = int(row[key])
        row["pass_rate_bp"] = (
            row["units_passed"] * 10000 // row["units_tested"] if row["units_tested"] else None
        )
    return rows
