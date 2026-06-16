"""Access and telemetry reminder generators.

Split from :mod:`standfast.notification_operations` at the
round-34 seam: that module reached the size cap, and portal
grants plus telematics form one access/telemetry group.
Record-only; nothing is sent anywhere.
"""

from __future__ import annotations

from datetime import date

from standfast.notification_generators import queue_internal, week_key
from standfast.portal_access_reports import expiring_grants
from standfast.store import Database, Row
from standfast.telematics_reports import telematics_summary


def run_portal_grant_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Active portal grants expiring within thirty days."""
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=expiring_grants(db, as_of=as_of, within_days=30),
        template_code="portal_grant_expiring",
        variables=(
            ("grant_reference", "reference"),
            "contact_name",
            "contact_email",
            "customer_name",
            "sections",
            "valid_to",
            "days_remaining",
        ),
        dedupe_key=lambda row: f"portal-grant:expiry:{row['id']}:{row['valid_to']}",
        entity_type="portal_access_grant",
        entity_id="id",
        due_on="valid_to",
    )


def run_telematics_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Active vehicles with no ping inside the stale window."""
    summary = telematics_summary(db, as_of=as_of, stale_days=7)
    rows = []
    for row in summary["vehicles"]:
        if row["stale"] and row["status"] == "active":
            rows.append({**row, "last_ping_at": row["last_ping_at"] or "never"})
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
        template_code="telematics_stale",
        variables=("registration", "last_ping_at"),
        dedupe_key=lambda row: f"telematics:stale:{row['vehicle_id']}:{week_key(as_of)}",
        entity_type="vehicle",
        entity_id="vehicle_id",
    )
