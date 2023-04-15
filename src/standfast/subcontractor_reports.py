"""Subcontractor reports: spend, commitments, expiry watch."""

from __future__ import annotations

from datetime import date

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all
from standfast.subcontractors import list_subcontractors
from standfast.validate import require_non_negative_int


def subcontractor_spend_report(db: Database, *, year: int) -> list[Row]:
    """Per firm: agreed, invoiced, approved-unpaid and paid in a year.

    Paid counts invoices paid in the year; committed counts work
    orders scheduled in the year that were not cancelled. The two
    are different questions and are never netted together.
    """
    if not 2000 <= year <= 2100:
        raise ValidationError("year must be between 2000 and 2100", code="year_invalid")
    start, end = f"{year}-01-01", f"{year}-12-31"
    with db.read() as conn:
        committed = fetch_all(
            conn,
            "SELECT subcontractor_id, COUNT(*) AS orders,"
            " SUM(agreed_price_cents) AS committed_cents"
            " FROM subcontractor_work_orders WHERE status != 'cancelled'"
            " AND scheduled_date BETWEEN ? AND ? GROUP BY subcontractor_id",
            (start, end),
        )
        invoiced = fetch_all(
            conn,
            "SELECT subcontractor_id, COUNT(*) AS invoices,"
            " SUM(amount_cents) AS invoiced_cents,"
            " SUM(CASE WHEN status = 'paid' AND paid_on BETWEEN ? AND ?"
            "     THEN amount_cents ELSE 0 END) AS paid_cents,"
            " SUM(CASE WHEN status = 'approved' THEN amount_cents ELSE 0 END)"
            "  AS approved_unpaid_cents,"
            " SUM(CASE WHEN status = 'disputed' THEN amount_cents ELSE 0 END)"
            "  AS disputed_cents"
            " FROM subcontractor_invoices GROUP BY subcontractor_id",
            (start, end),
        )
        names = {
            int(row["id"]): row
            for row in fetch_all(conn, "SELECT id, reference, name, trade FROM subcontractors")
        }
    by_id: dict[int, Row] = {}
    for row in committed:
        entry = by_id.setdefault(int(row["subcontractor_id"]), _blank(names, row))
        entry["work_orders"] = int(row["orders"])
        entry["committed_cents"] = int(row["committed_cents"])
    for row in invoiced:
        entry = by_id.setdefault(int(row["subcontractor_id"]), _blank(names, row))
        entry["invoices"] = int(row["invoices"])
        entry["invoiced_cents"] = int(row["invoiced_cents"])
        entry["paid_cents"] = int(row["paid_cents"])
        entry["approved_unpaid_cents"] = int(row["approved_unpaid_cents"])
        entry["disputed_cents"] = int(row["disputed_cents"])
    return [by_id[key] for key in sorted(by_id, key=lambda k: str(by_id[k]["name"]))]


def _blank(names: dict[int, Row], row: Row) -> Row:
    firm = names[int(row["subcontractor_id"])]
    return {
        "subcontractor_id": int(row["subcontractor_id"]),
        "reference": firm["reference"],
        "name": firm["name"],
        "trade": firm["trade"],
        "work_orders": 0,
        "committed_cents": 0,
        "invoices": 0,
        "invoiced_cents": 0,
        "paid_cents": 0,
        "approved_unpaid_cents": 0,
        "disputed_cents": 0,
    }


def subcontractor_expiry_report(db: Database, *, as_of: date, within_days: int = 30) -> list[Row]:
    """Firms whose insurance or certification expires soon or lapsed."""
    require_non_negative_int(within_days, field="within days")
    rows: list[Row] = []
    for firm in list_subcontractors(db, status="active", as_of=as_of):
        for field, state_field in (
            ("insurance_expires_on", "insurance_state"),
            ("certification_expires_on", "certification_state"),
        ):
            expires = firm[field]
            if expires is None:
                if field == "insurance_expires_on":
                    rows.append(
                        {
                            "subcontractor_id": firm["id"],
                            "reference": firm["reference"],
                            "name": firm["name"],
                            "document": "insurance",
                            "expires_on": None,
                            "state": "unrecorded",
                            "days_remaining": None,
                        }
                    )
                continue
            days = (date.fromisoformat(str(expires)) - as_of).days
            if days <= within_days:
                rows.append(
                    {
                        "subcontractor_id": firm["id"],
                        "reference": firm["reference"],
                        "name": firm["name"],
                        "document": field.removesuffix("_expires_on"),
                        "expires_on": expires,
                        "state": firm[state_field],
                        "days_remaining": days,
                    }
                )
    return sorted(rows, key=lambda row: (str(row["expires_on"] or ""), str(row["name"])))
