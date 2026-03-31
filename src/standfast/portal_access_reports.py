"""Portal access reports: expiring grants and log summaries.

Counts are set-based; a grant with no log rows still appears in
the summary with zeroes, because "never used" is exactly what a
reviewer is looking for. Denied checks are counted separately --
a denial is the control working, not an error to hide.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.errors import ValidationError
from standfast.portal_access import grant_state
from standfast.store import Database, Row, fetch_all, filtered_rows


def expiring_grants(db: Database, *, as_of: date, within_days: int = 30) -> list[Row]:
    """Active grants expiring in the window, soonest first."""
    if within_days < 0:
        raise ValidationError("within days must not be negative", code="portal_window_invalid")
    horizon = as_of + timedelta(days=within_days)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT g.*, c.name AS customer_name FROM portal_access_grants g"
            " JOIN customers c ON c.id = g.customer_id"
            " WHERE g.status = 'active' AND g.valid_from <= ?"
            " AND g.valid_to BETWEEN ? AND ? ORDER BY g.valid_to, g.id",
            (as_of.isoformat(), as_of.isoformat(), horizon.isoformat()),
        )
    for row in rows:
        row["state"] = grant_state(row, as_of)
        row["section_list"] = str(row["sections"]).split(",")
        row["days_remaining"] = (date.fromisoformat(str(row["valid_to"])) - as_of).days
    return rows


def access_summary(db: Database, *, as_of: date, customer_id: int | None = None) -> Row:
    """Per-grant log counts plus totals, unused grants included."""
    rows = filtered_rows(
        db,
        "SELECT g.id, g.reference, g.customer_id, c.name AS customer_name,"
        " g.contact_name, g.contact_email, g.sections, g.status,"
        " g.valid_from, g.valid_to,"
        " COUNT(l.id) AS log_entries,"
        " COALESCE(SUM(l.outcome = 'allowed'), 0) AS allowed,"
        " COALESCE(SUM(l.outcome = 'denied'), 0) AS denied,"
        " COALESCE(SUM(l.action = 'generate' AND l.outcome = 'allowed'), 0)"
        "   AS generations,"
        " MAX(l.recorded_on) AS last_access_on"
        " FROM portal_access_grants g"
        " JOIN customers c ON c.id = g.customer_id"
        " LEFT JOIN portal_access_log l ON l.grant_id = g.id",
        filters={"g.customer_id = ?": customer_id},
        suffix=" GROUP BY g.id ORDER BY g.valid_to, g.id",
    )
    for row in rows:
        row["state"] = grant_state(row, as_of)
        row["section_list"] = str(row["sections"]).split(",")
    return {
        "as_of": as_of.isoformat(),
        "grants": rows,
        "grant_count": len(rows),
        "active_grants": sum(1 for row in rows if row["state"] == "active"),
        "expired_grants": sum(1 for row in rows if row["state"] == "expired"),
        "revoked_grants": sum(1 for row in rows if row["state"] == "revoked"),
        "log_entries": sum(int(row["log_entries"]) for row in rows),
        "denied": sum(int(row["denied"]) for row in rows),
        "generations": sum(int(row["generations"]) for row in rows),
        "unused_grants": sum(1 for row in rows if int(row["log_entries"]) == 0),
    }


def access_log(
    db: Database,
    *,
    grant_id: int | None = None,
    customer_id: int | None = None,
    outcome: str | None = None,
) -> list[Row]:
    """Log rows newest first, optionally narrowed."""
    if outcome is not None and outcome not in ("allowed", "denied"):
        raise ValidationError(
            f"outcome must be allowed or denied: {outcome!r}", code="portal_outcome_invalid"
        )
    return filtered_rows(
        db,
        "SELECT l.*, g.reference AS grant_reference, g.contact_email,"
        " c.name AS customer_name FROM portal_access_log l"
        " JOIN portal_access_grants g ON g.id = l.grant_id"
        " JOIN customers c ON c.id = g.customer_id",
        filters={
            "l.grant_id = ?": grant_id,
            "g.customer_id = ?": customer_id,
            "l.outcome = ?": outcome,
        },
        suffix=" ORDER BY l.recorded_on DESC, l.id DESC",
    )
