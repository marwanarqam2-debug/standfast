"""Ageing and SLA reports for customer service requests."""

from __future__ import annotations

from datetime import date

from standfast.money import basis_points
from standfast.requests import OPEN_STATUSES, REQUEST_KINDS, decorate_request
from standfast.store import Database, Row, fetch_all

_SELECT = (
    "SELECT r.*, c.name AS customer_name, h.reference AS hire_reference,"
    " j.reference AS job_reference FROM service_requests r"
    " JOIN customers c ON c.id = r.customer_id"
    " LEFT JOIN hires h ON h.id = r.hire_id"
    " LEFT JOIN jobs j ON j.id = r.scheduled_job_id"
)

# Ageing buckets in days since the request was made.
AGE_BUCKETS: tuple[tuple[str, int, int | None], ...] = (
    ("0-2", 0, 2),
    ("3-7", 3, 7),
    ("8-14", 8, 14),
    ("15-30", 15, 30),
    ("31+", 31, None),
)


def ageing_report(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open requests oldest-SLA first, with age and breach state."""
    effective = as_of or date.today()
    placeholders = ", ".join("?" for _ in OPEN_STATUSES)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            _SELECT
            + f" WHERE r.status IN ({placeholders})"
            + " ORDER BY r.sla_due_on, r.requested_on, r.id",
            OPEN_STATUSES,
        )
    decorated = [decorate_request(row, as_of=effective) for row in rows]
    for row in decorated:
        age = int(row["age_days"])
        row["age_bucket"] = next(
            label
            for label, low, high in AGE_BUCKETS
            if age >= low and (high is None or age <= high)
        )
    return decorated


def sla_report(
    db: Database,
    *,
    period_start: date,
    period_end: date,
    as_of: date | None = None,
) -> list[Row]:
    """SLA outcomes per request kind for requests made in a period.

    Completed requests count as met/missed against their frozen due
    date; still-open requests past due count as breached. The
    attainment rate is exact basis points over decided requests
    (met + missed + breached), or None when nothing is decided.
    """
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            _SELECT + " WHERE r.requested_on BETWEEN ? AND ? ORDER BY r.id",
            (period_start.isoformat(), period_end.isoformat()),
        )
    decorated = [decorate_request(row, as_of=effective) for row in rows]
    report: list[Row] = []
    for kind in REQUEST_KINDS:
        subset = [row for row in decorated if row["kind"] == kind]
        met = sum(1 for row in subset if row["sla_state"] == "met")
        missed = sum(1 for row in subset if row["sla_state"] == "missed")
        breached = sum(1 for row in subset if row["sla_state"] == "breached")
        decided = met + missed + breached
        report.append(
            {
                "kind": kind,
                "total": len(subset),
                "open": sum(1 for row in subset if row["status"] in OPEN_STATUSES),
                "completed": sum(1 for row in subset if row["status"] == "completed"),
                "cancelled": sum(1 for row in subset if row["status"] == "cancelled"),
                "rejected": sum(1 for row in subset if row["status"] == "rejected"),
                "sla_met": met,
                "sla_missed": missed,
                "sla_breached_open": breached,
                "sla_attainment_bp": basis_points(met, decided),
            }
        )
    return report


def ageing_summary(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open-request counts per ageing bucket and breach state."""
    rows = ageing_report(db, as_of=as_of)
    summary: list[Row] = []
    for label, _low, _high in AGE_BUCKETS:
        subset = [row for row in rows if row["age_bucket"] == label]
        summary.append(
            {
                "age_bucket": label,
                "open": len(subset),
                "breached": sum(1 for row in subset if row["sla_state"] == "breached"),
                "urgent": sum(1 for row in subset if row["priority"] == "urgent"),
            }
        )
    return summary
