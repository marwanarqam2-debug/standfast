"""Core operational analytics: stock, hire summary, exposure, audit.

Rewritten set-based when reporting consolidated into
:mod:`standfast.analytics`: customer exposure is one aggregate query
(the previous implementation loaded every live hire, line and invoice
into Python). Chargeable weeks in SQL mirror
:func:`standfast.billing.chargeable_weeks` -- ceil(days/7), minimum
one -- using integer division.
"""

from __future__ import annotations

import json
from datetime import date

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one


def stock_report(db: Database) -> list[Row]:
    """Every component with its pools and derived availability."""
    with db.read() as conn:
        return fetch_all(conn, "SELECT * FROM component_availability ORDER BY category, sku")


def low_stock(db: Database, *, threshold: int = 0) -> list[Row]:
    """Components whose availability is at or below ``threshold``."""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM component_availability WHERE available <= ? ORDER BY available, sku",
            (threshold,),
        )


def hire_summary(db: Database) -> Row:
    """Counts of hires by status, plus units currently out."""
    with db.read() as conn:
        by_status = fetch_all(
            conn, "SELECT status, COUNT(*) AS n FROM hires GROUP BY status ORDER BY status"
        )
        units = fetch_one(
            conn,
            "SELECT COALESCE(SUM(hl.quantity - hl.returned_quantity"
            " - hl.damaged_quantity - hl.lost_quantity), 0) AS units_out"
            " FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
            " WHERE h.status = 'on_hire'",
        )
    return {
        "hires_by_status": {str(row["status"]): int(row["n"]) for row in by_status},
        "units_on_hire": int(units["units_out"]) if units else 0,
    }


def customer_exposure(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Credit exposure per customer: live hires plus unpaid invoices.

    ``total_exposure_cents`` is the expected value of reserved and
    on-hire contracts plus positive balances on issued invoices.
    Deposits held are reported but not netted off -- a deposit is
    security against damage, and netting it would flatter the number.
    ``credit_headroom_cents`` is ``None`` when no limit is set (zero
    means unset, as everywhere). Every customer appears, so the
    report doubles as the credit-control review list.
    """
    effective = (as_of or date.today()).isoformat()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "WITH live AS ("
            " SELECT h.customer_id, COUNT(DISTINCT h.id) AS live_hires,"
            "  COALESCE(SUM(hl.quantity * hl.weekly_rate_cents"
            "    * MAX(1, (CAST(julianday(h.expected_end_date)"
            "        - julianday(h.start_date) AS INTEGER) + 6) / 7)), 0)"
            "    AS live_hire_value_cents"
            " FROM hires h LEFT JOIN hire_lines hl ON hl.hire_id = h.id"
            " WHERE h.status IN ('reserved', 'on_hire') GROUP BY h.customer_id),"
            " deposits AS ("
            " SELECT customer_id, SUM(deposit_cents) AS deposits_held_cents"
            " FROM hires WHERE status IN ('reserved', 'on_hire') GROUP BY customer_id),"
            " balances AS ("
            " SELECT i.customer_id, i.status,"
            "  i.total_cents"
            "   - (SELECT COALESCE(SUM(amount_cents), 0) FROM payments p"
            "      WHERE p.invoice_id = i.id)"
            "   - (SELECT COALESCE(SUM(amount_cents), 0) FROM credit_notes cn"
            "      WHERE cn.invoice_id = i.id) AS balance_cents,"
            "  i.total_cents, i.due_on FROM invoices i),"
            " invoice_totals AS ("
            " SELECT customer_id,"
            "  SUM(CASE WHEN status = 'issued' AND balance_cents > 0 THEN 1 ELSE 0 END)"
            "    AS unpaid_invoice_count,"
            "  SUM(CASE WHEN status = 'issued' AND balance_cents > 0"
            "    THEN balance_cents ELSE 0 END) AS unpaid_balance_cents,"
            "  SUM(CASE WHEN status = 'issued' AND balance_cents > 0 AND due_on < ?"
            "    THEN balance_cents ELSE 0 END) AS overdue_balance_cents,"
            "  SUM(CASE WHEN status = 'draft' THEN 1 ELSE 0 END) AS draft_invoice_count,"
            "  SUM(CASE WHEN status = 'draft' THEN total_cents ELSE 0 END)"
            "    AS draft_invoice_total_cents"
            " FROM balances GROUP BY customer_id)"
            " SELECT c.id AS customer_id, c.name AS customer_name,"
            "  c.status AS customer_status, c.credit_limit_cents, c.payment_terms_days,"
            "  COALESCE(l.live_hires, 0) AS live_hires,"
            "  COALESCE(l.live_hire_value_cents, 0) AS live_hire_value_cents,"
            "  COALESCE(d.deposits_held_cents, 0) AS deposits_held_cents,"
            "  COALESCE(i.unpaid_invoice_count, 0) AS unpaid_invoice_count,"
            "  COALESCE(i.unpaid_balance_cents, 0) AS unpaid_balance_cents,"
            "  COALESCE(i.overdue_balance_cents, 0) AS overdue_balance_cents,"
            "  COALESCE(i.draft_invoice_count, 0) AS draft_invoice_count,"
            "  COALESCE(i.draft_invoice_total_cents, 0) AS draft_invoice_total_cents"
            " FROM customers c"
            " LEFT JOIN live l ON l.customer_id = c.id"
            " LEFT JOIN deposits d ON d.customer_id = c.id"
            " LEFT JOIN invoice_totals i ON i.customer_id = c.id"
            " ORDER BY c.name, c.id",
            (effective,),
        )
    for row in rows:
        for key in (
            "customer_id",
            "credit_limit_cents",
            "payment_terms_days",
            "live_hires",
            "live_hire_value_cents",
            "deposits_held_cents",
            "unpaid_invoice_count",
            "unpaid_balance_cents",
            "overdue_balance_cents",
            "draft_invoice_count",
            "draft_invoice_total_cents",
        ):
            row[key] = int(row[key])
        total = row["unpaid_balance_cents"] + row["live_hire_value_cents"]
        limit = row["credit_limit_cents"]
        row["total_exposure_cents"] = total
        row["credit_headroom_cents"] = limit - total if limit > 0 else None
        row["over_credit_limit"] = limit > 0 and total > limit
    return rows


def audit_trail(
    db: Database,
    *,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor: str | None = None,
    action: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 50,
) -> list[Row]:
    """Most recent audit entries first; ``detail`` decoded from JSON.

    Filters combine: entity, actor, exact action, and a created-at
    date range (``since``/``until`` are ISO dates, inclusive).
    """
    if limit <= 0:
        raise ValidationError("limit must be positive", code="int_not_positive")
    clauses: list[str] = []
    params: list[object] = []
    for column, value in (
        ("entity_type", entity_type),
        ("entity_id", entity_id),
        ("actor", actor),
        ("action", action),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value)
    if since is not None:
        clauses.append("substr(created_at, 1, 10) >= ?")
        params.append(since)
    if until is not None:
        clauses.append("substr(created_at, 1, 10) <= ?")
        params.append(until)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            f"SELECT * FROM audit_log{where} ORDER BY id DESC LIMIT ?",  # noqa: S608
            (*params, limit),
        )
    for row in rows:
        row["detail"] = json.loads(str(row["detail"]))
    return rows
