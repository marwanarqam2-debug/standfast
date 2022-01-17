"""Read-only reporting over the operational data.

Reports derive everything from the same tables the write paths maintain --
there are no cached counters to drift. Each report is a set-based query;
nothing loads a whole table into Python to do arithmetic SQL can do.
"""

from __future__ import annotations

import json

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


def customer_exposure(db: Database) -> list[Row]:
    """Live hire value and deposits held, per customer with live hires."""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT c.id AS customer_id, c.name AS customer_name,"
            " COUNT(DISTINCT h.id) AS live_hires,"
            " COALESCE(SUM(h.deposit_cents), 0) AS deposits_held_cents"
            " FROM customers c JOIN hires h ON h.customer_id = c.id"
            " WHERE h.status IN ('reserved', 'on_hire')"
            " GROUP BY c.id, c.name ORDER BY c.name, c.id",
        )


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
