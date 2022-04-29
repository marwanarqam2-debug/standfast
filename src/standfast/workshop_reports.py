"""Workshop reports: the queue, turnaround, and repair versus replace."""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all
from standfast.workshop import PRIORITY_RANK


def repair_queue(db: Database, *, as_of: date | None = None) -> list[Row]:
    """Open repair orders in the order the workshop should take them.

    Urgent before high before normal before low; within a priority,
    oldest first. Age counts from the raised date. Awaiting-parts
    orders stay in the queue -- they are still owed -- with their
    status shown so nobody starts them twice.
    """
    today = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT ro.*, c.sku, c.name AS component_name FROM repair_orders ro"
            " JOIN components c ON c.id = ro.component_id"
            " WHERE ro.status IN ('queued', 'in_progress', 'awaiting_parts')",
        )
    for row in rows:
        row["age_days"] = (today - date.fromisoformat(str(row["raised_on"]))).days
        row["priority_rank"] = PRIORITY_RANK[str(row["priority"])]
    rows.sort(
        key=lambda row: (
            int(row["priority_rank"]),
            str(row["raised_on"]),
            int(row["id"]),
        )
    )
    return rows
