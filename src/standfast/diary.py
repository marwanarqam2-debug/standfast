"""The read side of the diary: fetching, listing and overdue jobs.

Writes live in :mod:`standfast.jobs`; everything here is a query over
the same rows, joined with the hire, customer, site, crew and vehicle
names a human reading the diary actually needs.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from standfast.errors import ValidationError
from standfast.jobs import JOB_KINDS, JOB_SELECT, JOB_STATUSES, _job_row
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_choice


def get_job(db: Database, job_id: int) -> Row:
    with db.read() as conn:
        return _job_row(conn, job_id)


def list_jobs(
    db: Database,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    crew_id: int | None = None,
    vehicle_id: int | None = None,
    status: str | None = None,
    kind: str | None = None,
    hire_id: int | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, JOB_STATUSES, field="job status")
    if kind is not None:
        kind = require_choice(kind, JOB_KINDS, field="job kind")
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError(
            f"date-to ({date_to.isoformat()}) is before date-from ({date_from.isoformat()})",
            code="date_range_invalid",
        )
    # Fixed fragments selected by which filters are present; values
    # are always bound parameters.
    filters: list[tuple[str, Any]] = [
        ("j.scheduled_date >= ?", date_from.isoformat() if date_from else None),
        ("j.scheduled_date <= ?", date_to.isoformat() if date_to else None),
        ("j.crew_id = ?", crew_id),
        ("j.vehicle_id = ?", vehicle_id),
        ("j.status = ?", status),
        ("j.kind = ?", kind),
        ("j.hire_id = ?", hire_id),
    ]
    clauses = [fragment for fragment, value in filters if value is not None]
    params = tuple(value for _fragment, value in filters if value is not None)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            JOB_SELECT + where + " ORDER BY j.scheduled_date, j.start_time, j.id",
            params,
        )


def overdue_jobs(db: Database, *, as_of: date) -> list[Row]:
    """Live jobs whose scheduled date has passed, most overdue first."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            JOB_SELECT + " WHERE j.status IN ('scheduled', 'in_progress')"
            " AND j.scheduled_date < ?"
            " ORDER BY j.scheduled_date, j.start_time, j.id",
            (as_of.isoformat(),),
        )
    for row in rows:
        row["days_overdue"] = (as_of - date.fromisoformat(str(row["scheduled_date"]))).days
    return rows
