"""Webhook delivery reporting: is the outbox healthy?

Per subscription: event counts by status, delivery success ratio
in basis points over attempted events (delivered + dead; ``None``
when nothing has finished, never a fake 0% or 100%), oldest queued
age in days, and the dead-letter list with last errors so an
operator can decide retry versus cancel.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from standfast.money import basis_points
from standfast.store import Database, Row, fetch_all


def delivery_report(db: Database, *, as_of: date | None = None) -> Row:
    effective = as_of or date.today()
    with db.read() as conn:
        subscriptions = fetch_all(
            conn,
            "SELECT s.id, s.name, s.url, s.status,"
            " SUM(CASE WHEN e.status = 'queued' THEN 1 ELSE 0 END) AS queued,"
            " SUM(CASE WHEN e.status = 'delivered' THEN 1 ELSE 0 END) AS delivered,"
            " SUM(CASE WHEN e.status = 'dead' THEN 1 ELSE 0 END) AS dead,"
            " SUM(CASE WHEN e.status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,"
            " MIN(CASE WHEN e.status = 'queued' THEN e.created_at END) AS oldest_queued_at"
            " FROM webhook_subscriptions s"
            " LEFT JOIN webhook_events e ON e.subscription_id = s.id"
            " GROUP BY s.id ORDER BY s.id",
        )
        dead = fetch_all(
            conn,
            "SELECT e.id, e.event_type, e.attempts, e.last_error, e.created_at,"
            " s.name AS subscription_name FROM webhook_events e"
            " JOIN webhook_subscriptions s ON s.id = e.subscription_id"
            " WHERE e.status = 'dead' ORDER BY e.id",
        )
    for row in subscriptions:
        for key in ("queued", "delivered", "dead", "cancelled"):
            row[key] = int(row[key] or 0)
        finished = row["delivered"] + row["dead"]
        row["success_basis_points"] = basis_points(int(row["delivered"]), int(finished))
        oldest = row.pop("oldest_queued_at")
        if oldest:
            queued_on = datetime.fromisoformat(str(oldest)).astimezone(timezone.utc).date()
            row["oldest_queued_days"] = max(0, (effective - queued_on).days)
        else:
            row["oldest_queued_days"] = None
    return {
        "as_of": effective.isoformat(),
        "subscriptions": subscriptions,
        "dead_letters": dead,
        "totals": {
            "queued": sum(int(r["queued"]) for r in subscriptions),
            "delivered": sum(int(r["delivered"]) for r in subscriptions),
            "dead": sum(int(r["dead"]) for r in subscriptions),
        },
    }
