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
