"""Doctor: deep consistency checks beyond the health report.

``health`` answers "is this database openable and at the right
schema". ``doctor`` answers "does the data still agree with
itself": stock pools that cannot exceed what the yard owns,
availability that cannot go negative, invoice and quote totals
that reconcile, references that were never left pending, audit
rows that name an actor, and saved designs whose stored result
still matches recomputing their spec. Each check reports a count
and a plain-language detail; problems make the exit code 1 (a
negative answer), an unusable database makes it 2.
"""

from __future__ import annotations

import json
import sqlite3

from standfast.design_kinds import compute_design
from standfast.errors import StandfastError
from standfast.health import health_check
from standfast.store import Database, Row, fetch_all, fetch_one


def _check(name: str, problems: int, ok_detail: str, problem_detail: str) -> Row:
    return {
        "name": name,
        "status": "ok" if problems == 0 else "problem",
        "problems": problems,
        "detail": ok_detail if problems == 0 else problem_detail,
    }


def _count(conn: sqlite3.Connection, sql: str) -> int:
    row = fetch_one(conn, sql)
    return int(row["n"]) if row else 0


def _pool_checks(conn: sqlite3.Connection) -> list[Row]:
    incoherent = _count(
        conn,
        "SELECT COUNT(*) AS n FROM components"
        " WHERE stock_damaged + stock_lost > stock_total"
        " OR stock_damaged < 0 OR stock_lost < 0 OR stock_total < 0",
    )
    negative = _count(
        conn,
        "SELECT COUNT(*) AS n FROM component_availability WHERE available < 0",
    )
    located = _count(
        conn,
        "SELECT COUNT(*) AS n FROM ("
        " SELECT cl.component_id, SUM(cl.quantity) AS located, c.stock_total"
        " FROM component_locations cl JOIN components c ON c.id = cl.component_id"
        " GROUP BY cl.component_id HAVING located > c.stock_total)",
    )
    return [
        _check(
            "stock_pools_coherent",
            incoherent,
            "damaged + lost never exceeds owned stock",
            f"{incoherent} component(s) with damaged + lost exceeding owned stock",
        ),
        _check(
            "availability_non_negative",
            negative,
            "no component is committed beyond what the yard owns",
            f"{negative} component(s) with negative availability (over-committed)",
        ),
        _check(
            "located_within_owned",
            located,
            "located stock never exceeds owned stock",
            f"{located} component(s) located in yards beyond owned stock",
        ),
    ]


def _money_checks(conn: sqlite3.Connection) -> list[Row]:
    invoices = _count(
        conn,
        "SELECT COUNT(*) AS n FROM invoices"
        " WHERE total_cents != subtotal_cents + tax_cents - deposit_applied_cents",
    )
    quotes = _count(
        conn,
        "SELECT COUNT(*) AS n FROM quotes WHERE total_cents != subtotal_cents + tax_cents",
    )
    payments = _count(
        conn,
        "SELECT COUNT(*) AS n FROM ("
        " SELECT i.id FROM invoices i JOIN payments p ON p.invoice_id = i.id"
        " GROUP BY i.id HAVING SUM(p.amount_cents) > i.total_cents"
        " AND i.total_cents >= 0)",
    )
    return [
        _check(
            "invoice_totals_reconcile",
            invoices,
            "every invoice total is subtotal + tax - deposit",
            f"{invoices} invoice(s) whose total does not reconcile",
        ),
        _check(
            "quote_totals_reconcile",
            quotes,
            "every quote total is subtotal + tax (deposit held on top)",
            f"{quotes} quote(s) whose total does not reconcile",
        ),
        _check(
            "payments_within_invoice",
            payments,
            "payments never exceed the invoiced total",
            f"{payments} invoice(s) paid beyond their total",
        ),
    ]


def _record_checks(conn: sqlite3.Connection) -> list[Row]:
    pending = 0
    for table in (
        "hires",
        "quotes",
        "invoices",
        "designs",
        "deliveries",
        "jobs",
        "insurance_policies",
        "insurance_claims",
        "route_plans",
        "snags",
    ):
        pending += _count(conn, f"SELECT COUNT(*) AS n FROM {table} WHERE reference = 'pending'")  # noqa: S608
    blank_actor = _count(conn, "SELECT COUNT(*) AS n FROM audit_log WHERE TRIM(actor) = ''")
    orphans = len(conn.execute("PRAGMA foreign_key_check").fetchall())
    return [
        _check(
            "references_assigned",
            pending,
            "no record was left with a pending reference",
            f"{pending} record(s) still carrying a pending reference",
        ),
        _check(
            "audit_actors_named",
            blank_actor,
            "every audit row names an actor",
            f"{blank_actor} audit row(s) with a blank actor",
        ),
        _check(
            "foreign_keys_intact",
            orphans,
            "no foreign-key violations",
            f"{orphans} foreign-key violation(s)",
        ),
    ]


def _insurance_checks(conn: sqlite3.Connection) -> list[Row]:
    lapsed = _count(
        conn,
        "SELECT COUNT(DISTINCT p.kind) AS n FROM insurance_policies p"
        " WHERE p.status = 'active' AND p.valid_to < date('now')"
        " AND NOT EXISTS (SELECT 1 FROM insurance_policies q"
        "  WHERE q.kind = p.kind AND q.status = 'active'"
        "  AND q.valid_from <= date('now') AND q.valid_to >= date('now'))",
    )
    return [
        _check(
            "insurance_cover_current",
            lapsed,
            "no insurance kind has lapsed without a renewal in force",
            f"{lapsed} insurance kind(s) lapsed with no renewal in force",
        )
    ]


def _subcontractor_checks(conn: sqlite3.Connection) -> list[Row]:
    uninsured_open = _count(
        conn,
        "SELECT COUNT(*) AS n FROM subcontractor_work_orders w"
        " JOIN subcontractors s ON s.id = w.subcontractor_id"
        " WHERE w.status IN ('issued', 'in_progress')"
        " AND (s.insurance_expires_on IS NULL"
        "      OR s.insurance_expires_on < w.scheduled_date)",
    )
    return [
        _check(
            "subcontractor_insurance_covers_work",
            uninsured_open,
            "every open work order is covered by the firm's insurance",
            f"{uninsured_open} open work order(s) beyond the firm's insurance",
        )
    ]


def _design_checks(conn: sqlite3.Connection) -> list[Row]:
    mismatched = 0
    rows = fetch_all(conn, "SELECT kind, spec_json, result_json FROM designs")
    for row in rows:
        try:
            recomputed = compute_design(str(row["kind"]), json.loads(str(row["spec_json"])))
        except (StandfastError, ValueError):
            mismatched += 1
            continue
        stored = json.loads(str(row["result_json"]))
        if recomputed.total_components != stored.get("total_components"):
            mismatched += 1
    return [
        _check(
            "designs_recompute",
            mismatched,
            "every saved design still recomputes to its stored result",
            f"{mismatched} saved design(s) no longer recompute to the stored result",
        )
    ]


def _dispatch_checks(conn: sqlite3.Connection) -> list[Row]:
    double_routed = _count(
        conn,
        "SELECT COUNT(*) AS n FROM ("
        " SELECT s.delivery_id FROM route_stops s"
        " JOIN route_plans r ON r.id = s.route_plan_id"
        " WHERE r.status IN ('draft', 'confirmed')"
        " GROUP BY s.delivery_id HAVING COUNT(*) > 1)",
    )
    wrong_date = _count(
        conn,
        "SELECT COUNT(*) AS n FROM route_stops s"
        " JOIN route_plans r ON r.id = s.route_plan_id"
        " JOIN deliveries d ON d.id = s.delivery_id"
        " WHERE r.status IN ('draft', 'confirmed')"
        " AND d.scheduled_date != r.plan_date",
    )
    gaps = _count(
        conn,
        "SELECT COUNT(*) AS n FROM route_plans r"
        " WHERE r.status != 'cancelled' AND EXISTS ("
        "  SELECT 1 FROM route_stops s WHERE s.route_plan_id = r.id)"
        " AND (SELECT MAX(sequence) FROM route_stops WHERE route_plan_id = r.id)"
        "     != (SELECT COUNT(*) FROM route_stops WHERE route_plan_id = r.id)",
    )
    return [
        _check(
            "deliveries_routed_once",
            double_routed,
            "no delivery sits on two live routes",
            f"{double_routed} deliver(ies) on more than one live route",
        ),
        _check(
            "route_stops_on_plan_date",
            wrong_date,
            "every live route stop is scheduled on the plan date",
            f"{wrong_date} route stop(s) scheduled on a different date",
        ),
        _check(
            "route_sequences_contiguous",
            gaps,
            "route stop sequences run 1..n without gaps",
            f"{gaps} route(s) with a gapped stop sequence",
        ),
    ]


def _site_checks(conn: sqlite3.Connection) -> list[Row]:
    snag_site = _count(
        conn,
        "SELECT COUNT(*) AS n FROM snags s JOIN hires h ON h.id = s.hire_id"
        " WHERE s.site_id != h.site_id",
    )
    overlaps = _count(
        conn,
        "SELECT COUNT(*) AS n FROM site_inductions a"
        " JOIN site_inductions b ON b.site_id = a.site_id"
        "  AND b.member_id = a.member_id AND b.id > a.id"
        " WHERE a.revoked_on IS NULL AND b.revoked_on IS NULL"
        " AND a.inducted_on <= b.expires_on AND b.inducted_on <= a.expires_on",
    )
    fuel_rollback = _count(
        conn,
        "SELECT COUNT(*) AS n FROM fuel_logs f"
        " WHERE EXISTS (SELECT 1 FROM fuel_logs g"
        "  WHERE g.vehicle_id = f.vehicle_id AND g.id < f.id"
        "  AND g.odometer_km > f.odometer_km)",
    )
    return [
        _check(
            "snags_on_hire_site",
            snag_site,
            "every snag sits on its hire's site",
            f"{snag_site} snag(s) recorded against the wrong site",
        ),
        _check(
            "inductions_do_not_overlap",
            overlaps,
            "no member holds overlapping inductions for one site",
            f"{overlaps} overlapping induction pair(s)",
        ),
        _check(
            "fuel_odometers_monotonic",
            fuel_rollback,
            "fuel-log odometers never run backwards",
            f"{fuel_rollback} fuel log(s) below an earlier odometer reading",
        ),
    ]


def _commercial_checks(conn: sqlite3.Connection) -> list[Row]:
    over_allocated = _count(
        conn,
        "SELECT COUNT(*) AS n FROM ("
        " SELECT budget_id FROM budget_allocations"
        " GROUP BY budget_id HAVING SUM(allocation_bp) > 10000)",
    )
    lines_outside = _count(
        conn,
        "SELECT COUNT(*) AS n FROM budget_lines bl"
        " JOIN budgets b ON b.id = bl.budget_id"
        " WHERE bl.month < b.start_month"
        " OR bl.month > strftime('%Y-%m', b.start_month || '-01',"
        "     '+' || (b.months - 1) || ' months')",
    )
    active_without_lines = _count(
        conn,
        "SELECT COUNT(*) AS n FROM budgets b WHERE b.status = 'active'"
        " AND NOT EXISTS (SELECT 1 FROM budget_lines bl WHERE bl.budget_id = b.id)",
    )
    quote_mismatch = _count(
        conn,
        "SELECT COUNT(*) AS n FROM tenders t"
        " JOIN quotes q ON q.id = t.converted_quote_id"
        " WHERE q.customer_id != t.customer_id",
    )
    return [
        _check(
            "budget_allocations_within_100_percent",
            over_allocated,
            "no budget allocates more than 100% across yards",
            f"{over_allocated} budget(s) allocated beyond 100%",
        ),
        _check(
            "budget_lines_within_period",
            lines_outside,
            "every budget line falls inside its budget period",
            f"{lines_outside} budget line(s) outside the budget period",
        ),
        _check(
            "active_budgets_have_lines",
            active_without_lines,
            "every active budget carries at least one line",
            f"{active_without_lines} active budget(s) without lines",
        ),
        _check(
            "tender_quotes_match_customer",
            quote_mismatch,
            "every converted tender quote belongs to the tender customer",
            f"{quote_mismatch} tender quote(s) for a different customer",
        ),
    ]


def _kit_tag_credit_checks(conn: sqlite3.Connection) -> list[Row]:
    retired_in_kit = _count(
        conn,
        "SELECT COUNT(*) AS n FROM kit_items ki"
        " JOIN kits k ON k.id = ki.kit_id"
        " JOIN components c ON c.id = ki.component_id"
        " WHERE k.status = 'active' AND c.status != 'active'",
    )
    empty_active = _count(
        conn,
        "SELECT COUNT(*) AS n FROM kits k WHERE k.status = 'active'"
        " AND NOT EXISTS (SELECT 1 FROM kit_items ki WHERE ki.kit_id = k.id)",
    )
    tags_over_pool = _count(
        conn,
        "SELECT COUNT(*) AS n FROM ("
        " SELECT c.id FROM components c"
        " JOIN tagged_units t ON t.component_id = c.id"
        "   AND t.status NOT IN ('lost', 'retired')"
        " GROUP BY c.id"
        " HAVING COUNT(*) > c.stock_total - c.stock_lost)",
    )
    damaged_over_pool = _count(
        conn,
        "SELECT COUNT(*) AS n FROM ("
        " SELECT c.id FROM components c"
        " JOIN tagged_units t ON t.component_id = c.id AND t.status = 'damaged'"
        " GROUP BY c.id HAVING COUNT(*) > c.stock_damaged)",
    )
    out_without_line = _count(
        conn,
        "SELECT COUNT(*) AS n FROM tagged_units t"
        " WHERE t.status = 'on_hire' AND NOT EXISTS ("
        "   SELECT 1 FROM hire_lines hl"
        "   WHERE hl.hire_id = t.hire_id AND hl.component_id = t.component_id)",
    )
    snapshot_mismatch = _count(
        conn,
        "SELECT COUNT(*) AS n FROM credit_score_snapshots"
        " WHERE score IS NOT NULL AND score != timeliness_points + overdue_points"
        "   + utilisation_points + tenure_points + volume_points",
    )
    return [
        _check(
            "active_kits_use_active_components",
            retired_in_kit,
            "no active kit contains a retired component",
            f"{retired_in_kit} kit item(s) reference a retired component",
        ),
        _check(
            "active_kits_have_items",
            empty_active,
            "every active kit has at least one item",
            f"{empty_active} active kit(s) are empty",
        ),
        _check(
            "tagged_units_within_pool",
            tags_over_pool,
            "tagged units never exceed the pool they name",
            f"{tags_over_pool} component(s) have more tags than pooled units",
        ),
        _check(
            "tagged_damaged_within_pool",
            damaged_over_pool,
            "damaged tagged units never exceed the damaged pool",
            f"{damaged_over_pool} component(s) have more damaged tags than damaged stock",
        ),
        _check(
            "tagged_out_matches_hire_lines",
            out_without_line,
            "every unit scanned out matches a hire line",
            f"{out_without_line} unit(s) scanned out without a hire line",
        ),
        _check(
            "credit_snapshots_sum_to_score",
            snapshot_mismatch,
            "every credit snapshot's components sum to its score",
            f"{snapshot_mismatch} credit snapshot(s) do not sum to their score",
        ),
    ]


def doctor_report(db: Database) -> Row:
    """Run every deep check; ``exit_code`` 0 clean, 1 problems, 2 unusable."""
    health = health_check(db)
    if health["status"] != "ok":
        return {
            "status": "error",
            "exit_code": 2,
            "health": health,
            "checks": [],
            "problems": 0,
        }
    try:
        with db.read() as conn:
            checks = [
                *_pool_checks(conn),
                *_money_checks(conn),
                *_record_checks(conn),
                *_design_checks(conn),
                *_insurance_checks(conn),
                *_subcontractor_checks(conn),
                *_dispatch_checks(conn),
                *_site_checks(conn),
                *_commercial_checks(conn),
                *_kit_tag_credit_checks(conn),
            ]
    except sqlite3.Error as exc:
        return {
            "status": "error",
            "exit_code": 2,
            "health": health,
            "detail": str(exc),
            "checks": [],
            "problems": 0,
        }
    problems = sum(int(check["problems"]) for check in checks)
    return {
        "status": "ok" if problems == 0 else "problems",
        "exit_code": 0 if problems == 0 else 1,
        "health": health,
        "checks": checks,
        "problems": problems,
    }
