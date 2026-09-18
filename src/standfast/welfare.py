"""Crew welfare checks: fatigue measured, not guessed.

A welfare check snapshots one member's timesheet minutes over a
stated window: worked minutes (standard, overtime and travel),
the overtime share, distinct days worked, rest days inside the
window and the longest unbroken streak of worked days. The fatigue
band is derived from configured thresholds with exact rational
arithmetic -- average weekly minutes is a fraction, never a rounded
float -- and the reasons are recorded in the audit detail so a band
can always be explained after the fact.

Sick and holiday entries are not worked minutes; training counts as
worked because the member was at work. Rest days are window days
with no worked entry, stated as such: a member with no timesheet at
all reads as fully rested, which the summary surfaces rather than
hiding. Completing a check is segregated from whoever ran it, and
an action arising from a check cannot be marked done by whoever
raised it -- welfare paperwork signed off by its own author is not
a control.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.settings import setting_values
from standfast.store import (
    Database,
    Row,
    fetch_all,
    filtered_rows,
    require_row,
    transition_row,
)
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_status,
    require_text,
)
from standfast.workforce import member_row

WELFARE_STATUSES = ("open", "completed", "cancelled")
FATIGUE_BANDS = ("ok", "watch", "high")
ACTION_KINDS = (
    "rest_day",
    "overtime_cap",
    "training",
    "medical_referral",
    "supervision",
    "other",
)
ACTION_STATUSES = ("open", "done", "cancelled")
NEAR_MISS_CATEGORIES = (
    "falling_object",
    "slip_trip",
    "manual_handling",
    "vehicle",
    "electrical",
    "structural",
    "weather",
    "other",
)
NEAR_MISS_SEVERITIES = ("low", "medium", "high", "critical")
NEAR_MISS_STATUSES = ("open", "reviewed", "closed")

_SELECT = (
    "SELECT w.*, m.name AS member_name, m.role AS member_role,"
    " c.name AS crew_name FROM welfare_checks w"
    " JOIN crew_members m ON m.id = w.member_id"
    " JOIN crews c ON c.id = m.crew_id"
)


def welfare_row(conn: sqlite3.Connection, check_id: int) -> Row:
    return require_row(
        conn,
        _SELECT + " WHERE w.id = ?",
        (check_id,),
        f"welfare check {check_id} does not exist",
        code="welfare_not_found",
    )


def _decorate(row: Row) -> Row:
    window_days = (
        date.fromisoformat(str(row["period_end"])) - date.fromisoformat(str(row["period_start"]))
    ).days + 1
    row["window_days"] = window_days
    weekly = Fraction(int(row["worked_minutes"]) * 7, window_days)
    row["weekly_minutes"] = weekly.numerator // weekly.denominator
    row["weekly_minutes_exact"] = f"{weekly.numerator}/{weekly.denominator}"
    worked = int(row["worked_minutes"])
    row["overtime_share_bp"] = int(row["overtime_minutes"]) * 10000 // worked if worked else None
    return row


def fatigue_band(
    *,
    worked_minutes: int,
    overtime_minutes: int,
    window_days: int,
    rest_days: int,
    longest_streak_days: int,
    watch_weekly: int,
    high_weekly: int,
    max_streak: int,
) -> tuple[str, list[str]]:
    """Derive the band and its reasons from exact window arithmetic."""
    weekly = Fraction(worked_minutes * 7, window_days)
    reasons: list[str] = []
    high = False
    watch = False
    if weekly >= high_weekly:
        high = True
        reasons.append(f"average {weekly} worked minutes/week at or above high {high_weekly}")
    elif weekly >= watch_weekly:
        watch = True
        reasons.append(f"average {weekly} worked minutes/week at or above watch {watch_weekly}")
    if longest_streak_days >= max_streak + 3:
        high = True
        reasons.append(f"{longest_streak_days} consecutive worked days")
    elif longest_streak_days > max_streak:
        watch = True
        reasons.append(f"{longest_streak_days} consecutive worked days over {max_streak}")
    if rest_days == 0 and window_days >= 14:
        high = True
        reasons.append(f"no rest day in {window_days} days")
    if worked_minutes and overtime_minutes * 4 > worked_minutes:
        watch = True
        reasons.append("overtime over a quarter of worked minutes")
    if high:
        return "high", reasons
    if watch:
        return "watch", reasons
    return "ok", reasons or ["within configured fatigue thresholds"]


def _window_stats(
    conn: sqlite3.Connection, member_id: int, start: date, end: date
) -> dict[str, int]:
    rows = fetch_all(
        conn,
        "SELECT e.entry_date, e.kind, SUM(e.minutes) AS minutes"
        " FROM timesheet_entries e JOIN timesheets t ON t.id = e.timesheet_id"
        " WHERE t.member_id = ? AND e.entry_date BETWEEN ? AND ?"
        " AND e.kind IN ('standard', 'overtime', 'travel', 'training')"
        " GROUP BY e.entry_date, e.kind ORDER BY e.entry_date",
        (member_id, start.isoformat(), end.isoformat()),
    )
    worked = sum(int(row["minutes"]) for row in rows)
    overtime = sum(int(row["minutes"]) for row in rows if row["kind"] == "overtime")
    travel = sum(int(row["minutes"]) for row in rows if row["kind"] == "travel")
    days = sorted({date.fromisoformat(str(row["entry_date"])) for row in rows})
    streak = longest = 0
    previous: date | None = None
    for day in days:
        streak = streak + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        longest = max(longest, streak)
        previous = day
    window_days = (end - start).days + 1
    return {
        "worked_minutes": worked,
        "overtime_minutes": overtime,
        "travel_minutes": travel,
        "days_worked": len(days),
        "rest_days": window_days - len(days),
        "longest_streak_days": longest,
        "window_days": window_days,
    }


def run_welfare_check(
    db: Database,
    *,
    actor: str,
    member_id: int,
    as_of: date | None = None,
    window_days: int = 28,
    findings: str | None = None,
    notes: str | None = None,
) -> Row:
    """Snapshot one member's fatigue window and derive the band."""
    actor = require_actor(actor)
    require_positive_int(window_days, field="window days")
    if window_days > 366:
        raise ValidationError("window days must be at most 366", code="welfare_window_too_long")
    end = as_of or date.today()
    start = end - timedelta(days=window_days - 1)
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        if not int(member["active"]):
            raise StateError(
                f"member {member['name']} is inactive; welfare checks cover active crew",
                code="welfare_member_inactive",
            )
        open_existing = fetch_all(
            conn,
            "SELECT id FROM welfare_checks WHERE member_id = ? AND status = 'open'",
            (member_id,),
        )
        if open_existing:
            raise ConflictError(
                f"member {member['name']} already has open welfare check "
                f"{open_existing[0]['id']}; complete or cancel it first",
                code="welfare_check_open_exists",
            )
        stats = _window_stats(conn, member_id, start, end)
        thresholds = setting_values(
            conn,
            (
                "welfare.watch_weekly_minutes",
                "welfare.high_weekly_minutes",
                "welfare.max_streak_days",
            ),
        )
        band, reasons = fatigue_band(
            worked_minutes=stats["worked_minutes"],
            overtime_minutes=stats["overtime_minutes"],
            window_days=window_days,
            rest_days=stats["rest_days"],
            longest_streak_days=stats["longest_streak_days"],
            watch_weekly=int(thresholds["watch_weekly_minutes"]),
            high_weekly=int(thresholds["high_weekly_minutes"]),
            max_streak=int(thresholds["max_streak_days"]),
        )
        cursor = conn.execute(
            "INSERT INTO welfare_checks (reference, member_id, period_start,"
            " period_end, worked_minutes, overtime_minutes, travel_minutes,"
            " days_worked, rest_days, longest_streak_days, fatigue_band,"
            " findings, checked_by, checked_on, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                start.isoformat(),
                end.isoformat(),
                stats["worked_minutes"],
                stats["overtime_minutes"],
                stats["travel_minutes"],
                stats["days_worked"],
                stats["rest_days"],
                stats["longest_streak_days"],
                band,
                optional_text(findings, field="findings", max_length=2000),
                actor,
                end.isoformat(),
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        check_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "welfare_checks", check_id, "WEL")
        db.audit(
            conn,
            actor,
            "welfare.check",
            "welfare_check",
            check_id,
            {"reference": reference, "member": member["name"], "band": band, "reasons": reasons},
        )
        row = _decorate(welfare_row(conn, check_id))
        row["fatigue_reasons"] = reasons
        return row


def get_welfare_check(db: Database, check_id: int) -> Row:
    with db.read() as conn:
        row = _decorate(welfare_row(conn, check_id))
        row["actions"] = fetch_all(
            conn,
            "SELECT * FROM welfare_actions WHERE welfare_check_id = ? ORDER BY id",
            (check_id,),
        )
        return row


def list_welfare_checks(
    db: Database,
    *,
    status: str | None = None,
    band: str | None = None,
    member_id: int | None = None,
) -> list[Row]:
    rows = filtered_rows(
        db,
        _SELECT,
        filters={
            "w.status = ?": choice_or_none(status, WELFARE_STATUSES, field="welfare status"),
            "w.fatigue_band = ?": choice_or_none(band, FATIGUE_BANDS, field="fatigue band"),
            "w.member_id = ?": member_id,
        },
        suffix=" ORDER BY w.id DESC",
    )
    return [_decorate(row) for row in rows]


def complete_welfare_check(
    db: Database,
    *,
    actor: str,
    check_id: int,
    completed_on: date | None = None,
) -> Row:
    """Segregated completion; open actions block it, named by count."""
    actor = require_actor(actor)

    def guard(conn: sqlite3.Connection, row: Row) -> None:
        if actor == row["checked_by"]:
            raise ValidationError(
                "the checker cannot complete their own welfare check",
                code="welfare_complete_segregated",
            )
        open_actions = fetch_all(
            conn,
            "SELECT id FROM welfare_actions WHERE welfare_check_id = ? AND status = 'open'",
            (check_id,),
        )
        if open_actions:
            raise StateError(
                f"{len(open_actions)} welfare action(s) still open; "
                "finish or cancel them before completing the check",
                code="welfare_actions_open",
            )

    row = transition_row(
        db,
        actor,
        "welfare_checks",
        check_id,
        welfare_row,
        ("open",),
        {
            "status": "completed",
            "completed_by": actor,
            "completed_on": (completed_on or date.today()).isoformat(),
        },
        action="welfare.complete",
        entity_type="welfare_check",
        code="welfare_transition_invalid",
        label="welfare check",
        tail=" and cannot be completed",
        guard=guard,
    )
    return _decorate(row)


def cancel_welfare_check(db: Database, *, actor: str, check_id: int, reason: str) -> Row:
    row = transition_row(
        db,
        actor,
        "welfare_checks",
        check_id,
        welfare_row,
        ("open",),
        {"status": "cancelled", "cancel_reason": require_text(reason, field="reason")},
        action="welfare.cancel",
        entity_type="welfare_check",
        code="welfare_transition_invalid",
        label="welfare check",
        tail=" and cannot be cancelled",
    )
    return _decorate(row)


def add_welfare_action(
    db: Database,
    *,
    actor: str,
    check_id: int,
    kind: str,
    description: str,
    owner: str,
    due_on: date,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, ACTION_KINDS, field="action kind")
    with db.transaction() as conn:
        check = welfare_row(conn, check_id)
        require_status(
            check,
            ("open",),
            label="welfare check",
            tail="; actions attach to an open check",
            code="welfare_action_check_closed",
        )
        cursor = conn.execute(
            "INSERT INTO welfare_actions (welfare_check_id, kind, description,"
            " owner, due_on, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                check_id,
                clean_kind,
                require_text(description, field="description", max_length=1000),
                require_text(owner, field="owner"),
                due_on.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        action_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "welfare.action_add",
            "welfare_check",
            check_id,
            {"action_id": action_id, "kind": clean_kind, "due_on": due_on.isoformat()},
        )
        return require_row(
            conn,
            "SELECT * FROM welfare_actions WHERE id = ?",
            (action_id,),
            f"welfare action {action_id} does not exist",
            code="welfare_action_not_found",
        )


def _action_row(conn: sqlite3.Connection, action_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM welfare_actions WHERE id = ?",
        (action_id,),
        f"welfare action {action_id} does not exist",
        code="welfare_action_not_found",
    )


def complete_welfare_action(
    db: Database,
    *,
    actor: str,
    action_id: int,
    evidence: str,
    completed_on: date | None = None,
) -> Row:
    actor = require_actor(actor)

    def guard(conn: sqlite3.Connection, row: Row) -> None:
        if actor == row["created_by"]:
            raise ValidationError(
                "whoever raised a welfare action cannot mark it done",
                code="welfare_action_segregated",
            )

    return transition_row(
        db,
        actor,
        "welfare_actions",
        action_id,
        _action_row,
        ("open",),
        {
            "status": "done",
            "completed_by": actor,
            "completed_on": (completed_on or date.today()).isoformat(),
            "evidence": require_text(evidence, field="evidence", max_length=1000),
        },
        action="welfare.action_done",
        entity_type="welfare_action",
        code="welfare_action_transition_invalid",
        label="welfare action",
        tail=" and cannot be completed",
        guard=guard,
    )


def cancel_welfare_action(db: Database, *, actor: str, action_id: int, reason: str) -> Row:
    return transition_row(
        db,
        actor,
        "welfare_actions",
        action_id,
        _action_row,
        ("open",),
        {"status": "cancelled", "cancel_reason": require_text(reason, field="reason")},
        action="welfare.action_cancel",
        entity_type="welfare_action",
        code="welfare_action_transition_invalid",
        label="welfare action",
        tail=" and cannot be cancelled",
    )
