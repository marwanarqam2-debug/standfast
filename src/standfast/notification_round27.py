"""Reminder generators for weather risk, overcommitment, lot closing.

Weather reminders scan the next three days of scheduled jobs and
queue one per at-risk job, deduped per job and date: a changed
forecast that clears the risk simply stops generating. Capacity
reminders name firm/dates where issued work exceeds stated
crews in the next fourteen days. Disposal reminders fire for
open lots closing within three days. All record-only; nothing
is sent anywhere.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.money import format_money
from standfast.notification_generators import reminder_items, run_internal_reminders
from standfast.store import Database, Row, fetch_all
from standfast.subcontractor_capacity import capacity_calendar
from standfast.weather_reports import job_weather_risk


def run_weather_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    report = job_weather_risk(db, date_from=as_of, date_to=as_of + timedelta(days=2))
    items = reminder_items(
        [row for row in report["jobs"] if row["risk"] == "at_risk"],
        template_code="weather_risk",
        variables=(
            "job_reference",
            ("job_kind", "kind"),
            "scheduled_date",
            ("breaches", lambda row: "; ".join(row["breaches"])),
            "forecast_reference",
        ),
        dedupe_key=lambda row: f"weather:risk:{row['job_id']}:{row['scheduled_date']}",
        entity_type="job",
        entity_id="job_id",
        due_on="scheduled_date",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_capacity_overcommit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    calendar = capacity_calendar(db, date_from=as_of, date_to=as_of + timedelta(days=13))
    items = reminder_items(
        [entry for entry in calendar["calendar"] if entry["overcommitted"]],
        template_code="subcontractor_overcommit",
        variables=(
            "subcontractor_name",
            ("capacity_date", "date"),
            "crews_available",
            "work_orders",
        ),
        dedupe_key=lambda row: f"subcontractor:overcommit:{row['subcontractor_id']}:{row['date']}",
        entity_type="subcontractor",
        entity_id="subcontractor_id",
        due_on="date",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_disposal_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    with db.read() as conn:
        lots = fetch_all(
            conn,
            "SELECT l.*, (SELECT MAX(b.amount_cents) FROM disposal_bids b"
            "  WHERE b.lot_id = l.id AND b.status = 'active') AS highest_bid_cents"
            " FROM disposal_lots l WHERE l.status = 'open'"
            " AND l.closes_on BETWEEN ? AND ? ORDER BY l.closes_on, l.id",
            (as_of.isoformat(), (as_of + timedelta(days=2)).isoformat()),
        )
    items = reminder_items(
        lots,
        template_code="disposal_closing",
        variables=(
            ("lot_reference", "reference"),
            ("lot_title", "title"),
            "closes_on",
            (
                "highest_bid",
                lambda row: (
                    format_money(int(row["highest_bid_cents"]))
                    if row["highest_bid_cents"] is not None
                    else "none yet"
                ),
            ),
            ("reserve", lambda row: format_money(int(row["reserve_cents"]))),
        ),
        dedupe_key=lambda row: f"disposal:closing:{row['id']}:{row['closes_on']}",
        entity_type="disposal_lot",
        due_on="closes_on",
    )
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)
