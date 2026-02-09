"""The training matrix: who holds what, and what is running out.

One row per active crew member, one cell per certification type
that member's role requires (configured requirements with that
role, any job kind) plus any type they actually hold. Each cell
states the position plainly:

* ``valid`` -- a live card expiring beyond the warning window
  (or never).
* ``expiring`` -- a live card expiring within the warning window.
* ``expired`` -- cards held, all lapsed.
* ``not_yet_valid`` -- only future-dated cards.
* ``revoked`` -- only revoked cards.
* ``missing`` -- required, never held.

The latest training record for the type rides along, so a booked
refresher that has not yet become a card is visible as evidence
without pretending to be eligibility. Set-based queries only:
members, requirements, cards and records are each fetched once.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.errors import ValidationError
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all

CELL_STATES = ("valid", "expiring", "expired", "not_yet_valid", "revoked", "missing")


def _cell_state(cards: list[Row], as_of: date, warning_days: int) -> tuple[str, Row | None]:
    live = [
        card
        for card in cards
        if card["revoked_on"] is None
        and date.fromisoformat(str(card["issued_on"])) <= as_of
        and (card["expires_on"] is None or date.fromisoformat(str(card["expires_on"])) >= as_of)
    ]
    if live:
        # The card that lasts longest is the member's position.
        best = max(
            live,
            key=lambda c: (c["expires_on"] is None, str(c["expires_on"] or "9999-12-31")),
        )
        if best["expires_on"] is None:
            return "valid", best
        expires = date.fromisoformat(str(best["expires_on"]))
        if expires <= as_of + timedelta(days=warning_days):
            return "expiring", best
        return "valid", best
    if not cards:
        return "missing", None
    if all(card["revoked_on"] is not None for card in cards):
        return "revoked", max(cards, key=lambda c: str(c["issued_on"]))
    future = [
        card
        for card in cards
        if card["revoked_on"] is None and date.fromisoformat(str(card["issued_on"])) > as_of
    ]
    if future and len(future) == len([c for c in cards if c["revoked_on"] is None]):
        return "not_yet_valid", min(future, key=lambda c: str(c["issued_on"]))
    lapsed = [card for card in cards if card["revoked_on"] is None]
    return "expired", max(lapsed, key=lambda c: str(c["expires_on"] or c["issued_on"]))


def training_matrix(
    db: Database,
    *,
    as_of: date | None = None,
    warning_days: int | None = None,
    crew_id: int | None = None,
) -> Row:
    if warning_days is None:
        warning_days = int(setting_value(db, "training.warning_days"))
    if warning_days < 0:
        raise ValidationError(
            f"warning days must not be negative: {warning_days}", code="warning_days_invalid"
        )
    effective = as_of or date.today()
    with db.read() as conn:
        members = fetch_all(
            conn,
            "SELECT m.id, m.name, m.role, m.crew_id, c.name AS crew_name"
            " FROM crew_members m JOIN crews c ON c.id = m.crew_id"
            " WHERE m.active = 1 AND (? IS NULL OR m.crew_id = ?)"
            " ORDER BY c.name, m.name",
            (crew_id, crew_id),
        )
        requirements = fetch_all(
            conn,
            "SELECT r.role, t.id AS type_id, t.code FROM certification_requirements r"
            " JOIN certification_types t ON t.id = r.certification_type_id"
            " WHERE r.role IS NOT NULL",
        )
        cards = fetch_all(
            conn,
            "SELECT cc.*, t.code FROM crew_certifications cc"
            " JOIN certification_types t ON t.id = cc.certification_type_id",
        )
        records = fetch_all(
            conn,
            "SELECT member_id, certification_type_id, completed_on, expires_on, result"
            " FROM training_records WHERE certification_type_id IS NOT NULL"
            " ORDER BY completed_on, id",
        )
        upcoming = fetch_all(
            conn,
            "SELECT b.member_id, c.certification_type_id, s.starts_on, b.status"
            " FROM training_bookings b"
            " JOIN training_sessions s ON s.id = b.session_id"
            " JOIN training_courses c ON c.id = s.course_id"
            " WHERE b.status IN ('booked', 'waitlisted') AND s.status = 'scheduled'"
            " AND c.certification_type_id IS NOT NULL ORDER BY s.starts_on, b.id",
        )
    required_by_role: dict[str, dict[int, str]] = {}
    for requirement in requirements:
        required_by_role.setdefault(str(requirement["role"]), {})[int(requirement["type_id"])] = (
            str(requirement["code"])
        )
    cards_by_member_type: dict[tuple[int, int], list[Row]] = {}
    held_types: dict[int, dict[int, str]] = {}
    for card_row in cards:
        key = (int(card_row["member_id"]), int(card_row["certification_type_id"]))
        cards_by_member_type.setdefault(key, []).append(card_row)
        held_types.setdefault(int(card_row["member_id"]), {})[
            int(card_row["certification_type_id"])
        ] = str(card_row["code"])
    latest_record: dict[tuple[int, int], Row] = {}
    for entry in records:
        latest_record[(int(entry["member_id"]), int(entry["certification_type_id"]))] = entry
    next_booking: dict[tuple[int, int], Row] = {}
    for upcoming_row in upcoming:
        key = (int(upcoming_row["member_id"]), int(upcoming_row["certification_type_id"]))
        next_booking.setdefault(key, upcoming_row)

    rows: list[Row] = []
    summary = {state: 0 for state in CELL_STATES}
    for member in members:
        member_id = int(member["id"])
        types = dict(required_by_role.get(str(member["role"]), {}))
        types.update(held_types.get(member_id, {}))
        cells: list[Row] = []
        for type_id, code in sorted(types.items(), key=lambda item: item[1]):
            state: str
            card: Row | None
            state, card = _cell_state(
                cards_by_member_type.get((member_id, type_id), []), effective, warning_days
            )
            summary[state] += 1
            record: Row | None = latest_record.get((member_id, type_id))
            booking: Row | None = next_booking.get((member_id, type_id))
            cells.append(
                {
                    "code": code,
                    "state": state,
                    "required": type_id in required_by_role.get(str(member["role"]), {}),
                    "expires_on": card["expires_on"] if card else None,
                    "issued_on": card["issued_on"] if card else None,
                    "latest_training_on": record["completed_on"] if record else None,
                    "latest_training_result": record["result"] if record else None,
                    "next_session_on": booking["starts_on"] if booking else None,
                    "next_session_status": booking["status"] if booking else None,
                }
            )
        rows.append(
            {
                "member_id": member_id,
                "member_name": member["name"],
                "role": member["role"],
                "crew_id": member["crew_id"],
                "crew_name": member["crew_name"],
                "cells": cells,
                "gaps": sum(1 for cell in cells if cell["required"] and cell["state"] != "valid"),
            }
        )
    return {
        "as_of": effective.isoformat(),
        "warning_days": warning_days,
        "members": rows,
        "summary": summary,
    }


def session_fill_report(db: Database, *, from_date: date | None = None) -> Row:
    """Scheduled sessions with fill ratio in basis points."""
    effective = from_date or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.id, s.starts_on, s.capacity, c.code AS course_code,"
            " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
            "   AND b.status = 'booked') AS booked_count,"
            " (SELECT COUNT(*) FROM training_bookings b WHERE b.session_id = s.id"
            "   AND b.status = 'waitlisted') AS waitlist_count"
            " FROM training_sessions s JOIN training_courses c ON c.id = s.course_id"
            " WHERE s.status = 'scheduled' AND s.starts_on >= ?"
            " ORDER BY s.starts_on, s.id",
            (effective.isoformat(),),
        )
    for row in rows:
        # Floors, unlike rates: fill never claims full early.
        row["fill_basis_points"] = int(row["booked_count"]) * 10_000 // int(row["capacity"])
    return {"from_date": effective.isoformat(), "sessions": rows}


def expiry_forecast(db: Database, *, as_of: date | None = None, within_days: int = 180) -> Row:
    """Required cards expiring within the window, grouped by type.

    Each member row says whether a refresher session is already
    booked -- the planning question is not just "what lapses" but
    "what lapses with nothing in the diary".
    """
    if within_days < 0:
        raise ValidationError(
            f"within days must not be negative: {within_days}", code="within_days_invalid"
        )
    effective = as_of or date.today()
    horizon = effective + timedelta(days=within_days)
    matrix = training_matrix(db, as_of=effective, warning_days=within_days)
    by_code: dict[str, list[Row]] = {}
    unbooked = 0
    for member in matrix["members"]:
        for cell in member["cells"]:
            if not cell["required"] or cell["state"] not in ("expiring", "expired", "missing"):
                continue
            if (
                cell["state"] == "expiring"
                and cell["expires_on"]
                and date.fromisoformat(str(cell["expires_on"])) > horizon
            ):
                continue
            booked = cell["next_session_on"] is not None
            if not booked:
                unbooked += 1
            by_code.setdefault(str(cell["code"]), []).append(
                {
                    "member_id": member["member_id"],
                    "member_name": member["member_name"],
                    "role": member["role"],
                    "state": cell["state"],
                    "expires_on": cell["expires_on"],
                    "next_session_on": cell["next_session_on"],
                    "booked": booked,
                }
            )
    groups = [
        {"code": code, "members": sorted(rows, key=lambda r: str(r["member_name"]))}
        for code, rows in sorted(by_code.items())
    ]
    return {
        "as_of": effective.isoformat(),
        "within_days": within_days,
        "horizon": horizon.isoformat(),
        "groups": groups,
        "members_at_risk": sum(len(group["members"]) for group in groups),
        "unbooked": unbooked,
    }
