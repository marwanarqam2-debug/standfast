"""Revenue and cash-collection analytics.

Revenue is recognised when an invoice is issued, ex-tax: the
subtotal is revenue, tax is collected for the state, and a deposit
applied is neither. Drafts and voids never count. Every report
takes an inclusive date range on ``issued_on`` (payments/credits on
their own dates for cash), aggregates in SQL, and fills empty months
with zeros so a series never silently skips a quiet month. Money is
integer cents throughout; totals reconcile to the invoice rows.
"""

from __future__ import annotations

from datetime import date

from standfast.analytics.common import basis_points, month_label, month_starts, require_range
from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all


def _bounds(date_from: date, date_to: date) -> tuple[str, str]:
    require_range(date_from, date_to)
    return date_from.isoformat(), date_to.isoformat()


def _filled_months(
    date_from: date, date_to: date, rows: list[Row], fields: tuple[str, ...]
) -> list[Row]:
    by_month = {str(row["month"]): row for row in rows}
    filled = []
    for start in month_starts(date_from, date_to):
        label = month_label(start)
        row = by_month.get(label, {"month": label})
        filled.append({"month": label, **{field: int(row.get(field) or 0) for field in fields}})
    return filled


def revenue_by_month(db: Database, *, date_from: date, date_to: date) -> Row:
    """Issued revenue per month: count, subtotal, tax, total, deposits."""
    bounds = _bounds(date_from, date_to)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT substr(i.issued_on, 1, 7) AS month, COUNT(*) AS invoice_count,"
            " SUM(i.subtotal_cents) AS revenue_cents, SUM(i.tax_cents) AS tax_cents,"
            " SUM(i.total_cents) AS total_cents,"
            " SUM(i.deposit_applied_cents) AS deposit_applied_cents"
            " FROM invoices i WHERE i.status = 'issued'"
            " AND i.issued_on BETWEEN ? AND ? GROUP BY month ORDER BY month",
            bounds,
        )
    fields = ("invoice_count", "revenue_cents", "tax_cents", "total_cents", "deposit_applied_cents")
    months = _filled_months(date_from, date_to, rows, fields)
    return {
        "date_from": bounds[0],
        "date_to": bounds[1],
        "months": months,
        **{field: sum(row[field] for row in months) for field in fields},
    }


def revenue_by_customer(
    db: Database, *, date_from: date, date_to: date, limit: int | None = None
) -> Row:
    """Revenue per customer, largest first; share in basis points.

    ``limit`` keeps the top N (the top-customers report); shares are
    of the whole range's revenue, not of the truncated list.
    """
    bounds = _bounds(date_from, date_to)
    if limit is not None and limit <= 0:
        raise ValidationError("limit must be positive", code="int_not_positive")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.id AS customer_id, c.name AS customer_name,"
            " COUNT(*) AS invoice_count, SUM(i.subtotal_cents) AS revenue_cents,"
            " SUM(i.tax_cents) AS tax_cents, SUM(i.total_cents) AS total_cents"
            " FROM invoices i JOIN customers c ON c.id = i.customer_id"
            " WHERE i.status = 'issued' AND i.issued_on BETWEEN ? AND ?"
            " GROUP BY c.id ORDER BY revenue_cents DESC, c.name, c.id",
            bounds,
        )
    total_revenue = sum(int(row["revenue_cents"]) for row in rows)
    customers = [
        {
            "customer_id": int(row["customer_id"]),
            "customer_name": row["customer_name"],
            "invoice_count": int(row["invoice_count"]),
            "revenue_cents": int(row["revenue_cents"]),
            "tax_cents": int(row["tax_cents"]),
            "total_cents": int(row["total_cents"]),
            "share_basis_points": basis_points(int(row["revenue_cents"]), total_revenue),
        }
        for row in rows
    ]
    return {
        "date_from": bounds[0],
        "date_to": bounds[1],
        "customers": customers[:limit] if limit is not None else customers,
        "customer_count": len(customers),
        "revenue_cents": total_revenue,
    }


def revenue_by_category(db: Database, *, date_from: date, date_to: date) -> Row:
    """Line revenue by component category, plus non-component kinds.

    Hire/damage/loss lines attribute to their component's category;
    transport and manual lines (no component) report under their
    kind. Line amounts are ex-tax and sum to the subtotal revenue.
    """
    bounds = _bounds(date_from, date_to)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT COALESCE(c.category, il.kind) AS category,"
            " COUNT(*) AS line_count, SUM(il.amount_cents) AS revenue_cents,"
            " SUM(CASE WHEN il.kind = 'hire' THEN il.amount_cents ELSE 0 END)"
            "   AS hire_cents,"
            " SUM(CASE WHEN il.kind IN ('damage', 'loss') THEN il.amount_cents ELSE 0 END)"
            "   AS damage_loss_cents"
            " FROM invoice_lines il JOIN invoices i ON i.id = il.invoice_id"
            " LEFT JOIN hire_lines hl ON hl.id = il.hire_line_id"
            " LEFT JOIN components c ON c.id = hl.component_id"
            " WHERE i.status = 'issued' AND i.issued_on BETWEEN ? AND ?"
            " GROUP BY 1 ORDER BY revenue_cents DESC, category",
            bounds,
        )
    total = sum(int(row["revenue_cents"]) for row in rows)
    categories = [
        {
            "category": row["category"],
            "line_count": int(row["line_count"]),
            "revenue_cents": int(row["revenue_cents"]),
            "hire_cents": int(row["hire_cents"]),
            "damage_loss_cents": int(row["damage_loss_cents"]),
            "share_basis_points": basis_points(int(row["revenue_cents"]), total),
        }
        for row in rows
    ]
    return {
        "date_from": bounds[0],
        "date_to": bounds[1],
        "categories": categories,
        "revenue_cents": total,
    }


def cash_collection_by_month(db: Database, *, date_from: date, date_to: date) -> Row:
    """Invoiced vs collected vs outstanding, per month.

    ``invoiced_cents`` is issued totals in the month,
    ``collected_cents`` payments received in the month,
    ``credited_cents`` credit notes issued in the month, and
    ``outstanding_cents`` the algebraic ledger balance at month end
    (all issued totals to date minus payments and credits to date;
    a refund due nets against money owed, unlike credit exposure).
    ``collection_basis_points`` is collected over invoiced for the
    month -- timing makes it exceed 100% in a catch-up month, which
    is the point of showing it.
    """
    bounds = _bounds(date_from, date_to)
    with db.read() as conn:
        invoiced = fetch_all(
            conn,
            "SELECT substr(issued_on, 1, 7) AS month, SUM(total_cents) AS amount"
            " FROM invoices WHERE status = 'issued' AND issued_on <= ?"
            " GROUP BY month",
            (bounds[1],),
        )
        collected = fetch_all(
            conn,
            "SELECT substr(p.paid_on, 1, 7) AS month, SUM(p.amount_cents) AS amount"
            " FROM payments p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE i.status = 'issued' AND p.paid_on <= ? GROUP BY month",
            (bounds[1],),
        )
        credited = fetch_all(
            conn,
            "SELECT substr(cn.issued_on, 1, 7) AS month, SUM(cn.amount_cents) AS amount"
            " FROM credit_notes cn JOIN invoices i ON i.id = cn.invoice_id"
            " WHERE i.status = 'issued' AND cn.issued_on <= ? GROUP BY month",
            (bounds[1],),
        )

    def by_month(rows: list[Row]) -> dict[str, int]:
        return {str(row["month"]): int(row["amount"]) for row in rows}

    invoiced_by, collected_by, credited_by = (
        by_month(invoiced),
        by_month(collected),
        by_month(credited),
    )
    # Opening balance: everything before the first reported month.
    first = month_label(date_from)
    outstanding = (
        sum(amount for month, amount in invoiced_by.items() if month < first)
        - sum(amount for month, amount in collected_by.items() if month < first)
        - sum(amount for month, amount in credited_by.items() if month < first)
    )
    months = []
    for start in month_starts(date_from, date_to):
        label = month_label(start)
        month_invoiced = invoiced_by.get(label, 0)
        month_collected = collected_by.get(label, 0)
        month_credited = credited_by.get(label, 0)
        outstanding += month_invoiced - month_collected - month_credited
        months.append(
            {
                "month": label,
                "invoiced_cents": month_invoiced,
                "collected_cents": month_collected,
                "credited_cents": month_credited,
                "outstanding_cents": outstanding,
                "collection_basis_points": basis_points(month_collected, month_invoiced),
            }
        )
    return {"date_from": bounds[0], "date_to": bounds[1], "months": months}
