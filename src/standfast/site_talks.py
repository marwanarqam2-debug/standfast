"""Toolbox talks and the site diary."""

from __future__ import annotations

from datetime import date

from standfast.errors import NotFoundError, ValidationError
from standfast.site_ops import _require_member, _require_site
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_choice, require_text

DIARY_CATEGORIES = (
    "general",
    "progress",
    "safety",
    "access",
    "weather",
    "visitor",
    "instruction",
)


def record_toolbox_talk(
    db: Database,
    *,
    actor: str,
    held_on: date,
    topic: str,
    presenter: str,
    attendee_member_ids: list[int],
    site_id: int | None = None,
    job_id: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_topic = require_text(topic, field="topic")
    clean_presenter = require_text(presenter, field="presenter")
    if not attendee_member_ids:
        raise ValidationError(
            "a toolbox talk needs at least one attendee", code="toolbox_no_attendees"
        )
    if len(set(attendee_member_ids)) != len(attendee_member_ids):
        raise ValidationError("attendee listed twice", code="toolbox_duplicate_attendee")
    with db.transaction() as conn:
        if site_id is not None:
            _require_site(conn, site_id)
        if job_id is not None:
            job = fetch_one(conn, "SELECT id FROM jobs WHERE id = ?", (job_id,))
            if job is None:
                raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
        for member_id in attendee_member_ids:
            _require_member(conn, member_id)
        cursor = conn.execute(
            "INSERT INTO toolbox_talks (site_id, job_id, held_on, topic,"
            " presenter, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id,
                job_id,
                held_on.isoformat(),
                clean_topic,
                clean_presenter,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        talk_id = int(cursor.lastrowid or 0)
        for member_id in attendee_member_ids:
            conn.execute(
                "INSERT INTO toolbox_attendees (talk_id, member_id) VALUES (?, ?)",
                (talk_id, member_id),
            )
        db.audit(
            conn,
            actor=actor,
            action="site.toolbox.record",
            entity_type="toolbox_talk",
            entity_id=talk_id,
            detail={"topic": clean_topic, "attendees": attendee_member_ids},
        )
    return get_toolbox_talk(db, talk_id)


def get_toolbox_talk(db: Database, talk_id: int) -> Row:
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT t.*, s.name AS site_name, j.reference AS job_reference"
            " FROM toolbox_talks t LEFT JOIN sites s ON s.id = t.site_id"
            " LEFT JOIN jobs j ON j.id = t.job_id WHERE t.id = ?",
            (talk_id,),
        )
        if row is None:
            raise NotFoundError(f"toolbox talk {talk_id} does not exist", code="toolbox_not_found")
        row["attendees"] = fetch_all(
            conn,
            "SELECT m.id AS member_id, m.name AS member_name"
            " FROM toolbox_attendees a JOIN crew_members m ON m.id = a.member_id"
            " WHERE a.talk_id = ? ORDER BY m.name",
            (talk_id,),
        )
    return row


def list_toolbox_talks(
    db: Database, *, site_id: int | None = None, member_id: int | None = None
) -> list[Row]:
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT t.*, s.name AS site_name,"
            " (SELECT COUNT(*) FROM toolbox_attendees a WHERE a.talk_id = t.id)"
            " AS attendee_count FROM toolbox_talks t"
            " LEFT JOIN sites s ON s.id = t.site_id"
            " WHERE (? IS NULL OR t.site_id = ?)"
            " AND (? IS NULL OR EXISTS (SELECT 1 FROM toolbox_attendees a"
            "   WHERE a.talk_id = t.id AND a.member_id = ?))"
            " ORDER BY t.held_on DESC, t.id DESC",
            (site_id, site_id, member_id, member_id),
        )
    return rows


def add_diary_entry(
    db: Database,
    *,
    actor: str,
    site_id: int,
    entry_date: date,
    entry: str,
    category: str = "general",
    hire_id: int | None = None,
    job_id: int | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_entry = require_text(entry, field="diary entry", max_length=2000)
    clean_category = require_choice(category, DIARY_CATEGORIES, field="diary category")
    with db.transaction() as conn:
        _require_site(conn, site_id)
        if hire_id is not None:
            hire = fetch_one(conn, "SELECT id, site_id FROM hires WHERE id = ?", (hire_id,))
            if hire is None:
                raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
            if hire["site_id"] is not None and int(hire["site_id"]) != site_id:
                raise ValidationError(
                    "hire belongs to a different site", code="diary_hire_site_mismatch"
                )
        if job_id is not None:
            job = fetch_one(conn, "SELECT id, site_id FROM jobs WHERE id = ?", (job_id,))
            if job is None:
                raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
            if job["site_id"] is not None and int(job["site_id"]) != site_id:
                raise ValidationError(
                    "job belongs to a different site", code="diary_job_site_mismatch"
                )
        cursor = conn.execute(
            "INSERT INTO site_diary_entries (site_id, hire_id, job_id,"
            " entry_date, category, entry, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id,
                hire_id,
                job_id,
                entry_date.isoformat(),
                clean_category,
                clean_entry,
                actor,
                db.now_iso(),
            ),
        )
        entry_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="site.diary.add",
            entity_type="site_diary_entry",
            entity_id=entry_id,
            detail={"site_id": site_id, "category": clean_category},
        )
        row = fetch_one(
            conn,
            "SELECT d.*, s.name AS site_name FROM site_diary_entries d"
            " JOIN sites s ON s.id = d.site_id WHERE d.id = ?",
            (entry_id,),
        )
    assert row is not None
    return row


def list_diary_entries(
    db: Database,
    *,
    site_id: int | None = None,
    hire_id: int | None = None,
    category: str | None = None,
) -> list[Row]:
    if category is not None:
        category = require_choice(category, DIARY_CATEGORIES, field="diary category")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT d.*, s.name AS site_name FROM site_diary_entries d"
            " JOIN sites s ON s.id = d.site_id"
            " WHERE (? IS NULL OR d.site_id = ?) AND (? IS NULL OR d.hire_id = ?)"
            " AND (? IS NULL OR d.category = ?)"
            " ORDER BY d.entry_date DESC, d.id DESC",
            (site_id, site_id, hire_id, hire_id, category, category),
        )


def toolbox_attendance_report(db: Database, *, date_from: date, date_to: date) -> list[Row]:
    """Talks attended per active crew member in a period.

    Members with no attendance are included with zero: the point of
    the report is finding who has not been at a talk.
    """
    if date_to < date_from:
        raise ValidationError("report end is before its start", code="toolbox_report_range")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT m.id AS member_id, m.name AS member_name,"
            " COUNT(a.talk_id) AS talks_attended,"
            " MAX(t.held_on) AS last_talk_on"
            " FROM crew_members m"
            " LEFT JOIN toolbox_attendees a ON a.member_id = m.id"
            " LEFT JOIN toolbox_talks t ON t.id = a.talk_id"
            "   AND t.held_on BETWEEN ? AND ?"
            " WHERE m.active = 1"
            " GROUP BY m.id, m.name"
            " ORDER BY talks_attended, m.name",
            (date_from.isoformat(), date_to.isoformat()),
        )
