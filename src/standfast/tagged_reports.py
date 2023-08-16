"""Tagged-unit reports: missing, stale and pool reconciliation."""

from __future__ import annotations

from datetime import date, timedelta

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_non_negative_int


def missing_tagged_units(db: Database, *, as_of: date) -> list[Row]:
    """Units that should have come back but are still scanned out.

    Missing means scanned to a hire that is no longer live, or to a
    live hire already past its expected end date.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT t.*, c.sku, h.reference AS hire_reference, h.status AS hire_status,"
            " h.expected_end_date"
            " FROM tagged_units t JOIN components c ON c.id = t.component_id"
            " JOIN hires h ON h.id = t.hire_id"
            " WHERE t.status = 'on_hire'"
            "   AND (h.status NOT IN ('reserved', 'on_hire') OR h.expected_end_date < ?)"
            " ORDER BY h.expected_end_date, t.code",
            (as_of.isoformat(),),
        )
    for row in rows:
        row["days_overdue"] = max(
            (as_of - date.fromisoformat(str(row["expected_end_date"]))).days, 0
        )
        row["reason"] = (
            "hire_not_live" if row["hire_status"] not in ("reserved", "on_hire") else "hire_overdue"
        )
    return rows


def stale_tagged_units(db: Database, *, as_of: date, stale_days: int = 90) -> list[Row]:
    """In-yard units not scanned for ``stale_days`` (or ever)."""
    require_non_negative_int(stale_days, field="stale days")
    cutoff = (as_of - timedelta(days=stale_days)).isoformat()
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT t.*, c.sku FROM tagged_units t"
            " JOIN components c ON c.id = t.component_id"
            " WHERE t.status = 'in_yard'"
            "   AND (t.last_scanned_at IS NULL OR substr(t.last_scanned_at, 1, 10) < ?)"
            " ORDER BY t.last_scanned_at, t.code",
            (cutoff,),
        )


def tagged_summary(db: Database) -> Row:
    """Counts by status plus per-component pool reconciliation.

    ``untagged_serviceable`` is what the pool holds that no tag names;
    it goes negative only if pooled counters were adjusted outside
    the scan rules, which is exactly what this report exists to show.
    """
    with db.read() as conn:
        by_status = {
            str(row["status"]): int(row["n"])
            for row in fetch_all(
                conn, "SELECT status, COUNT(*) AS n FROM tagged_units GROUP BY status"
            )
        }
        components = fetch_all(
            conn,
            "SELECT c.sku, c.stock_total, c.stock_damaged, c.stock_lost,"
            " SUM(CASE WHEN t.status = 'in_yard' THEN 1 ELSE 0 END) AS tagged_in_yard,"
            " SUM(CASE WHEN t.status = 'on_hire' THEN 1 ELSE 0 END) AS tagged_on_hire,"
            " SUM(CASE WHEN t.status = 'damaged' THEN 1 ELSE 0 END) AS tagged_damaged,"
            " SUM(CASE WHEN t.status = 'lost' THEN 1 ELSE 0 END) AS tagged_lost"
            " FROM components c JOIN tagged_units t ON t.component_id = c.id"
            " GROUP BY c.id ORDER BY c.sku",
        )
    for row in components:
        named = int(row["tagged_in_yard"]) + int(row["tagged_on_hire"]) + int(row["tagged_damaged"])
        row["tagged_named"] = named
        row["untagged_pool"] = int(row["stock_total"]) - int(row["stock_lost"]) - named
        row["damaged_reconciles"] = int(row["tagged_damaged"]) <= int(row["stock_damaged"])
    return {
        "by_status": by_status,
        "total": sum(by_status.values()),
        "components": components,
        "reconciles": all(
            int(row["untagged_pool"]) >= 0 and row["damaged_reconciles"] for row in components
        ),
    }


def scan_history(db: Database, *, code: str | None = None, limit: int = 100) -> list[Row]:
    if limit <= 0:
        raise ValidationError("limit must be positive", code="int_not_positive")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT e.*, t.code, c.sku FROM scan_events e"
            " JOIN tagged_units t ON t.id = e.tagged_unit_id"
            " JOIN components c ON c.id = t.component_id"
            " WHERE (? IS NULL OR t.code = ?) ORDER BY e.id DESC LIMIT ?",
            (code.upper() if code else None, code.upper() if code else None, limit),
        )


def tagged_labels(db: Database, *, status: str = "in_yard") -> list[Row]:
    """Label sheet rows for the printer: code, serial, component."""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT t.code, t.serial, c.sku, c.name AS component_name, t.status"
            " FROM tagged_units t JOIN components c ON c.id = t.component_id"
            " WHERE t.status = ? ORDER BY t.code",
            (status,),
        )


def tagged_by_yard(db: Database) -> list[Row]:
    """In-yard tagged units per yard (unlocated shown, not hidden)."""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT y.id AS yard_id, y.name AS yard_name,"
            " COUNT(t.id) AS in_yard_units,"
            " SUM(CASE WHEN t.status = 'damaged' THEN 1 ELSE 0 END) AS damaged_units"
            " FROM yards y"
            " LEFT JOIN yard_locations yl ON yl.yard_id = y.id"
            " LEFT JOIN tagged_units t ON t.yard_location_id = yl.id"
            "   AND t.status IN ('in_yard', 'damaged')"
            " GROUP BY y.id ORDER BY y.name",
        ) + fetch_all(
            conn,
            "SELECT NULL AS yard_id, '(unlocated)' AS yard_name,"
            " COUNT(*) AS in_yard_units,"
            " SUM(CASE WHEN status = 'damaged' THEN 1 ELSE 0 END) AS damaged_units"
            " FROM tagged_units"
            " WHERE yard_location_id IS NULL AND status IN ('in_yard', 'damaged')",
        )
