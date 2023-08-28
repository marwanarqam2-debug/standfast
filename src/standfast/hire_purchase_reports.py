"""Hire-purchase reports: arrears, portfolio, customer exposure.

Outstanding principal is schedule principal not yet covered by
payments (allocation is oldest-first, so principal covered is
principal of instalments whose paid amount reaches past their
interest -- computed row by row, exactly as settlement does).
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.errors import ValidationError
from standfast.hire_purchase import _schedule
from standfast.hire_purchase_lifecycle import arrears_detail
from standfast.store import Database, Row, fetch_all

_LIVE = ("active", "defaulted")


def _outstanding_principal(schedule: list[Row]) -> int:
    total = 0
    for row in schedule:
        paid = int(row["paid_cents"])
        interest_unpaid = max(int(row["interest_cents"]) - paid, 0)
        total += int(row["amount_cents"]) - paid - interest_unpaid
    return total


def arrears_report(db: Database, *, as_of: date) -> list[Row]:
    """Live agreements in arrears, worst (oldest) first."""
    rows: list[Row] = []
    with db.read() as conn:
        agreements = fetch_all(
            conn,
            "SELECT a.*, c.name AS customer_name FROM hp_agreements a"
            " JOIN customers c ON c.id = a.customer_id"
            " WHERE a.status IN ('active', 'defaulted') ORDER BY a.id",
        )
        for agreement in agreements:
            detail = arrears_detail(conn, agreement, as_of=as_of)
            if detail["arrears_cents"] == 0:
                continue
            rows.append(
                {
                    "agreement_id": agreement["id"],
                    "reference": agreement["reference"],
                    "customer_id": agreement["customer_id"],
                    "customer_name": agreement["customer_name"],
                    "status": agreement["status"],
                    **detail,
                }
            )
    rows.sort(key=lambda row: (-int(row["oldest_overdue_days"]), int(row["agreement_id"])))
    return rows


def portfolio_report(db: Database, *, as_of: date) -> Row:
    """Book totals: live agreements, principal out, arrears, deposits."""
    with db.read() as conn:
        agreements = fetch_all(conn, "SELECT * FROM hp_agreements ORDER BY id")
        by_status: dict[str, int] = {}
        principal = 0
        arrears = 0
        deposits_held = 0
        for agreement in agreements:
            status = str(agreement["status"])
            by_status[status] = by_status.get(status, 0) + 1
            if status in _LIVE:
                principal += _outstanding_principal(_schedule(conn, int(agreement["id"])))
                arrears += int(arrears_detail(conn, agreement, as_of=as_of)["arrears_cents"])
                deposits_held += int(agreement["deposit_cents"])
    return {
        "as_of": as_of.isoformat(),
        "agreements_by_status": by_status,
        "live_agreements": sum(by_status.get(status, 0) for status in _LIVE),
        "outstanding_principal_cents": principal,
        "arrears_cents": arrears,
        "deposits_held_cents": deposits_held,
    }


def customer_exposure(db: Database, *, as_of: date) -> list[Row]:
    """Per-customer live principal and arrears, largest exposure first."""
    exposure: dict[int, Row] = {}
    with db.read() as conn:
        agreements = fetch_all(
            conn,
            "SELECT a.*, c.name AS customer_name FROM hp_agreements a"
            " JOIN customers c ON c.id = a.customer_id"
            " WHERE a.status IN ('active', 'defaulted') ORDER BY a.id",
        )
        for agreement in agreements:
            customer_id = int(agreement["customer_id"])
            row = exposure.setdefault(
                customer_id,
                {
                    "customer_id": customer_id,
                    "customer_name": agreement["customer_name"],
                    "live_agreements": 0,
                    "outstanding_principal_cents": 0,
                    "arrears_cents": 0,
                },
            )
            row["live_agreements"] += 1
            row["outstanding_principal_cents"] += _outstanding_principal(
                _schedule(conn, int(agreement["id"]))
            )
            row["arrears_cents"] += int(
                arrears_detail(conn, agreement, as_of=as_of)["arrears_cents"]
            )
    return sorted(
        exposure.values(),
        key=lambda row: (-int(row["outstanding_principal_cents"]), int(row["customer_id"])),
    )


def due_report(db: Database, *, as_of: date, within_days: int = 30) -> list[Row]:
    """Unpaid instalments due in the next ``within_days`` (inclusive)."""
    if within_days < 0:
        raise ValidationError("within days must not be negative", code="hp_within_invalid")
    horizon = as_of + timedelta(days=within_days)
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT s.agreement_id, a.reference, a.customer_id,"
            " c.name AS customer_name, s.instalment_no, s.due_on,"
            " s.amount_cents - s.paid_cents AS unpaid_cents"
            " FROM hp_schedule s"
            " JOIN hp_agreements a ON a.id = s.agreement_id"
            " JOIN customers c ON c.id = a.customer_id"
            " WHERE a.status IN ('active', 'defaulted')"
            " AND s.paid_cents < s.amount_cents"
            " AND s.due_on > ? AND s.due_on <= ?"
            " ORDER BY s.due_on, s.agreement_id, s.instalment_no",
            (as_of.isoformat(), horizon.isoformat()),
        )
