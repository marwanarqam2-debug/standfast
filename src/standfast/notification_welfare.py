"""Welfare, design-check and near-miss reminder generators.

Record-only; nothing is sent anywhere. Open high-band welfare
checks, design checks open more than fourteen days, and serious
near misses still open are queued once per ISO week, so a
scheduled run never duplicates them.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.design_checks import list_design_checks
from standfast.notification_generators import queue_internal, week_key
from standfast.store import Database, Row
from standfast.welfare import list_welfare_checks
from standfast.welfare_near_miss import list_near_misses


def run_welfare_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue open high-band fatigue checks for segregated completion."""
    rows = [
        {**row, "days_open": (as_of - date.fromisoformat(str(row["checked_on"]))).days}
        for row in list_welfare_checks(db, status="open", band="high")
    ]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
        template_code="welfare_high_band",
        variables=(
            ("check_reference", "reference"),
            "member_name",
            "crew_name",
            "weekly_minutes",
            "longest_streak_days",
            "checked_by",
            "checked_on",
            "days_open",
        ),
        dedupe_key=lambda row: f"welfare:high:{row['id']}:{week_key(as_of)}",
        entity_type="welfare_check",
    )


def run_design_check_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue independent design checks open more than fourteen days."""
    cutoff = (as_of - timedelta(days=14)).isoformat()
    rows = [
        {
            **row,
            "days_open": (as_of - date.fromisoformat(str(row["requested_on"]))).days,
        }
        for row in list_design_checks(db, status="open")
        if str(row["requested_on"]) <= cutoff
    ]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
        template_code="design_check_stale",
        variables=(
            ("check_reference", "reference"),
            "design_reference",
            "design_name",
            "designer",
            "checker",
            "requested_on",
            "days_open",
            "open_critical",
            "open_major",
        ),
        dedupe_key=lambda row: f"design-check:stale:{row['id']}:{week_key(as_of)}",
        entity_type="design_check",
    )


def run_near_miss_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue serious near misses still awaiting segregated review."""
    rows = [
        {**row, "days_open": (as_of - date.fromisoformat(str(row["occurred_on"]))).days}
        for row in list_near_misses(db, status="open")
        if str(row["severity"]) in ("high", "critical")
    ]
    return queue_internal(
        db,
        actor=actor,
        as_of=as_of,
        rows=rows,
        template_code="near_miss_serious_open",
        variables=(
            ("near_miss_reference", "reference"),
            "occurred_on",
            "category",
            "severity",
            "reported_by",
            "days_open",
        ),
        dedupe_key=lambda row: f"near-miss:serious:{row['id']}:{week_key(as_of)}",
        entity_type="near_miss",
    )
