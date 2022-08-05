"""Core operational reports: stock, hire summary, exposure, audit.

Moved from the old ``standfast.reports`` module when reporting
consolidated into the :mod:`standfast.analytics` package. Aggregation
happens in SQL where SQL can express it; the one exception is live
hire value, which needs the weekly-billing arithmetic in
:mod:`standfast.billing`.
"""

from __future__ import annotations

import json
from datetime import date

from standfast.billing import chargeable_weeks
from standfast.errors import ValidationError
from standfast.receivables import list_invoices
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

    ``total_exposure_cents`` is what the yard stands to lose if the
    customer never pays again: the expected value of reserved and
    on-hire contracts plus positive balances on issued invoices.
    Deposits held are reported but not netted off -- a deposit is
    security against damage, and netting it would flatter the number.
    ``credit_headroom_cents`` is the limit minus exposure, or ``None``
    when no limit is set (a limit of zero means unset, as everywhere).
    Every customer appears, including those with no exposure, so the
    report doubles as the credit-control review list.
    """
    effective = as_of or date.today()
    with db.read() as conn:
        customers = fetch_all(conn, "SELECT * FROM customers ORDER BY name, id")
        live_hires = fetch_all(
            conn,
            "SELECT * FROM hires WHERE status IN ('reserved', 'on_hire') ORDER BY id",
        )
        live_lines = fetch_all(
            conn,
            "SELECT hl.hire_id, hl.quantity, hl.weekly_rate_cents FROM hire_lines hl"
            " JOIN hires h ON h.id = hl.hire_id"
            " WHERE h.status IN ('reserved', 'on_hire')",
        )
    lines_by_hire: dict[int, list[Row]] = {}
    for line in live_lines:
        lines_by_hire.setdefault(int(line["hire_id"]), []).append(line)
    hire_value: dict[int, int] = {}
    deposits: dict[int, int] = {}
    live_counts: dict[int, int] = {}
    for hire in live_hires:
        customer_id = int(hire["customer_id"])
        live_counts[customer_id] = live_counts.get(customer_id, 0) + 1
        deposits[customer_id] = deposits.get(customer_id, 0) + int(hire["deposit_cents"])
        weeks = chargeable_weeks(
            date.fromisoformat(str(hire["start_date"])),
            date.fromisoformat(str(hire["expected_end_date"])),
        )
        hire_value[customer_id] = hire_value.get(customer_id, 0) + sum(
            int(line["quantity"]) * int(line["weekly_rate_cents"]) * weeks
            for line in lines_by_hire.get(int(hire["id"]), [])
        )
    invoices_by_customer: dict[int, list[Row]] = {}
    for invoice in list_invoices(db, as_of=effective):
        invoices_by_customer.setdefault(int(invoice["customer_id"]), []).append(invoice)
    exposure = []
    for customer in customers:
        customer_id = int(customer["id"])
        invoices = invoices_by_customer.get(customer_id, [])
        unpaid = [
            invoice
            for invoice in invoices
            if invoice["lifecycle_status"] == "issued" and int(invoice["balance_cents"]) > 0
        ]
        drafts = [invoice for invoice in invoices if invoice["lifecycle_status"] == "draft"]
        unpaid_balance = sum(int(invoice["balance_cents"]) for invoice in unpaid)
        live_value = hire_value.get(customer_id, 0)
        total_exposure = unpaid_balance + live_value
        credit_limit = int(customer["credit_limit_cents"])
        exposure.append(
            {
                "customer_id": customer_id,
                "customer_name": customer["name"],
                "customer_status": customer["status"],
                "credit_limit_cents": credit_limit,
                "payment_terms_days": int(customer["payment_terms_days"]),
                "live_hires": live_counts.get(customer_id, 0),
                "live_hire_value_cents": live_value,
                "deposits_held_cents": deposits.get(customer_id, 0),
                "unpaid_invoice_count": len(unpaid),
                "unpaid_balance_cents": unpaid_balance,
                "overdue_balance_cents": sum(
                    int(invoice["balance_cents"]) for invoice in unpaid if invoice["is_overdue"]
                ),
                "draft_invoice_count": len(drafts),
                "draft_invoice_total_cents": sum(int(invoice["total_cents"]) for invoice in drafts),
                "total_exposure_cents": total_exposure,
                "credit_headroom_cents": (
                    credit_limit - total_exposure if credit_limit > 0 else None
                ),
                "over_credit_limit": credit_limit > 0 and total_exposure > credit_limit,
            }
        )
    return exposure


def audit_trail(
    db: Database,
    *,
    entity_type: str | None = None,
    entity_id: int | None = None,
    limit: int = 50,
) -> list[Row]:
    """Most recent audit entries first; ``detail`` decoded from JSON."""
    if limit <= 0:
        raise ValidationError("limit must be positive", code="int_not_positive")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM audit_log"
            " WHERE (? IS NULL OR entity_type = ?) AND (? IS NULL OR entity_id = ?)"
            " ORDER BY id DESC LIMIT ?",
            (entity_type, entity_type, entity_id, entity_id, limit),
        )
    for row in rows:
        row["detail"] = json.loads(str(row["detail"]))
    return rows
