"""Insurance renewal cases: expiry as a managed decision.

Opening a case snapshots the expiring policy's end as the due
date. Quotes are recorded exactly as offered -- insurer, cover,
excess, premium, window -- and compared against the expiring
policy, never silently normalised. Accepting a quote is
segregated from whoever opened the case and creates the
successor policy atomically: if the successor cannot be created
(a duplicate overlapping policy, say), the case stays open and
no half-renewal exists. Declining or lapsing needs a reason, so
a gap in cover is a recorded choice, not an oversight.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.insurance import create_policy, policy_state
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_date_range,
    require_segregated,
    require_status,
    require_text,
)

CASE_STATUSES = ("open", "accepted", "declined", "lapsed", "cancelled")


def _case_row(conn: sqlite3.Connection, case_id: int) -> Row:
    return require_row(
        conn,
        "SELECT c.*, p.reference AS policy_reference, p.kind AS policy_kind,"
        " p.insurer AS policy_insurer, p.policy_number AS policy_number,"
        " p.cover_limit_cents AS policy_cover_limit_cents,"
        " p.excess_cents AS policy_excess_cents,"
        " p.premium_cents AS policy_premium_cents,"
        " p.valid_from AS policy_valid_from, p.valid_to AS policy_valid_to,"
        " s.reference AS successor_reference"
        " FROM insurance_renewal_cases c"
        " JOIN insurance_policies p ON p.id = c.policy_id"
        " LEFT JOIN insurance_policies s ON s.id = c.successor_policy_id"
        " WHERE c.id = ?",
        (case_id,),
        f"renewal case {case_id} does not exist",
        code="renewal_case_not_found",
    )


def _decorate(row: Row, as_of: date) -> Row:
    row["days_to_due"] = (date.fromisoformat(str(row["due_on"])) - as_of).days
    row["overdue"] = row["status"] == "open" and row["days_to_due"] < 0
    return row


def open_renewal_case(
    db: Database,
    *,
    actor: str,
    policy_id: int,
    opened_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Open a renewal case against a live (not cancelled) policy."""
    actor = require_actor(actor)
    opened = opened_on or date.today()
    with db.transaction() as conn:
        policy = require_row(
            conn,
            "SELECT * FROM insurance_policies WHERE id = ?",
            (policy_id,),
            f"insurance policy {policy_id} does not exist",
            code="policy_not_found",
        )
        if policy["status"] == "cancelled":
            raise StateError(
                f"policy {policy['reference']} is cancelled and cannot be renewed",
                code="renewal_policy_cancelled",
            )
        existing = fetch_one(
            conn,
            "SELECT id, reference FROM insurance_renewal_cases"
            " WHERE policy_id = ? AND status = 'open'",
            (policy_id,),
        )
        if existing is not None:
            raise ConflictError(
                f"policy {policy['reference']} already has open renewal case"
                f" {existing['reference']}",
                code="renewal_case_open",
            )
        cursor = conn.execute(
            "INSERT INTO insurance_renewal_cases (reference, policy_id, opened_on,"
            " opened_by, due_on, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (
                policy_id,
                opened.isoformat(),
                actor,
                str(policy["valid_to"]),
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        case_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "insurance_renewal_cases", case_id, "REN")
        db.audit(
            conn,
            actor,
            "renewal.open",
            "insurance_renewal_case",
            case_id,
            {"reference": reference, "policy": policy["reference"], "due_on": policy["valid_to"]},
        )
        return _decorate(_case_row(conn, case_id), opened)


def get_renewal_case(db: Database, case_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        row = _decorate(_case_row(conn, case_id), as_of or date.today())
        row["quotes"] = fetch_all(
            conn,
            "SELECT * FROM insurance_renewal_quotes WHERE case_id = ? ORDER BY premium_cents, id",
            (case_id,),
        )
    return row


def list_renewal_cases(
    db: Database,
    *,
    status: str | None = None,
    policy_id: int | None = None,
    as_of: date | None = None,
) -> list[Row]:
    effective = as_of or date.today()
    rows = filtered_rows(
        db,
        "SELECT c.*, p.reference AS policy_reference, p.kind AS policy_kind,"
        " p.insurer AS policy_insurer, s.reference AS successor_reference"
        " FROM insurance_renewal_cases c"
        " JOIN insurance_policies p ON p.id = c.policy_id"
        " LEFT JOIN insurance_policies s ON s.id = c.successor_policy_id",
        filters={
            "c.status = ?": choice_or_none(status, CASE_STATUSES, field="renewal case status"),
            "c.policy_id = ?": policy_id,
        },
        suffix=" ORDER BY c.due_on, c.id",
    )
    return [_decorate(row, effective) for row in rows]


def add_renewal_quote(
    db: Database,
    *,
    actor: str,
    case_id: int,
    insurer: str,
    policy_number: str,
    cover_limit_cents: int,
    valid_from: date,
    valid_to: date,
    excess_cents: int = 0,
    premium_cents: int = 0,
    received_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Record one quote exactly as offered against an open case."""
    actor = require_actor(actor)
    clean_insurer = require_text(insurer, field="insurer")
    clean_number = require_text(policy_number, field="policy number", max_length=100)
    require_non_negative_cents(cover_limit_cents, field="cover limit")
    require_non_negative_cents(excess_cents, field="excess")
    require_non_negative_cents(premium_cents, field="premium")
    if cover_limit_cents == 0:
        raise ValidationError("cover limit must be positive", code="policy_cover_invalid")
    if excess_cents >= cover_limit_cents:
        raise ValidationError(
            "excess must stay below the cover limit", code="policy_excess_invalid"
        )
    require_date_range(valid_from, valid_to, start_field="valid from", end_field="valid to")
    received = received_on or date.today()
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            ("open",),
            code="renewal_case_not_open",
            label="renewal case",
            tail=" and cannot take quotes",
        )
        if valid_from.isoformat() <= str(case["policy_valid_to"]):
            raise ValidationError(
                f"quote cover starts {valid_from.isoformat()} but policy"
                f" {case['policy_reference']} runs to {case['policy_valid_to']};"
                " a renewal successor must start after the expiring policy ends",
                code="renewal_quote_overlap",
            )
        cursor = conn.execute(
            "INSERT INTO insurance_renewal_quotes (case_id, insurer, policy_number,"
            " cover_limit_cents, excess_cents, premium_cents, valid_from, valid_to,"
            " received_on, recorded_by, notes, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                case_id,
                clean_insurer,
                clean_number,
                cover_limit_cents,
                excess_cents,
                premium_cents,
                valid_from.isoformat(),
                valid_to.isoformat(),
                received.isoformat(),
                actor,
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        quote_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "renewal.quote",
            "insurance_renewal_case",
            case_id,
            {"reference": case["reference"], "insurer": clean_insurer, "quote_id": quote_id},
        )
        return require_row(
            conn,
            "SELECT * FROM insurance_renewal_quotes WHERE id = ?",
            (quote_id,),
            f"renewal quote {quote_id} does not exist",
            code="renewal_quote_not_found",
        )


def accept_renewal_quote(
    db: Database,
    *,
    actor: str,
    case_id: int,
    quote_id: int,
    decided_on: date | None = None,
    decision_reason: str | None = None,
) -> Row:
    """Accept one quote, creating the successor policy atomically.

    Segregated from the case opener. The successor is an ordinary
    policy of the same kind; every duplicate/overlap rule that
    guards policy creation guards it here, and a refusal rolls
    the whole acceptance back -- the case stays open.
    """
    actor = require_actor(actor)
    decided = decided_on or date.today()
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            ("open",),
            code="renewal_case_not_open",
            label="renewal case",
            tail=" and cannot be accepted",
        )
        require_segregated(
            actor,
            case["opened_by"],
            f"{actor} opened renewal case {case['reference']} and cannot accept a quote on it",
            code="renewal_segregation",
        )
        quote = require_row(
            conn,
            "SELECT * FROM insurance_renewal_quotes WHERE id = ? AND case_id = ?",
            (quote_id, case_id),
            f"renewal quote {quote_id} does not exist on case {case['reference']}",
            code="renewal_quote_not_found",
        )
        successor = create_policy(
            db,
            actor=actor,
            kind=str(case["policy_kind"]),
            insurer=str(quote["insurer"]),
            policy_number=str(quote["policy_number"]),
            cover_limit_cents=int(quote["cover_limit_cents"]),
            valid_from=date.fromisoformat(str(quote["valid_from"])),
            valid_to=date.fromisoformat(str(quote["valid_to"])),
            excess_cents=int(quote["excess_cents"]),
            premium_cents=int(quote["premium_cents"]),
            notes=f"Renewal of {case['policy_reference']} via {case['reference']}",
        )
        conn.execute(
            "UPDATE insurance_renewal_cases SET status = 'accepted',"
            " accepted_quote_id = ?, successor_policy_id = ?, decided_on = ?,"
            " decided_by = ?, decision_reason = ? WHERE id = ?",
            (
                quote_id,
                int(successor["id"]),
                decided.isoformat(),
                actor,
                optional_text(decision_reason, field="decision reason"),
                case_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "renewal.accept",
            "insurance_renewal_case",
            case_id,
            {
                "reference": case["reference"],
                "quote_id": quote_id,
                "successor": successor["reference"],
            },
        )
        return _decorate(_case_row(conn, case_id), decided)


def _decide_case(
    db: Database,
    *,
    actor: str,
    case_id: int,
    status: str,
    reason: str,
    decided_on: date | None,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="decision reason")
    decided = decided_on or date.today()
    with db.transaction() as conn:
        case = _case_row(conn, case_id)
        require_status(
            case,
            ("open",),
            code="renewal_case_not_open",
            label="renewal case",
            tail=f" and cannot be marked {status}",
        )
        if status == "lapsed" and decided.isoformat() <= str(case["due_on"]):
            raise ValidationError(
                f"renewal case {case['reference']} is due {case['due_on']};"
                " it cannot lapse before the policy it renews expires",
                code="renewal_lapse_early",
            )
        conn.execute(
            "UPDATE insurance_renewal_cases SET status = ?, decided_on = ?,"
            " decided_by = ?, decision_reason = ? WHERE id = ?",
            (status, decided.isoformat(), actor, clean_reason, case_id),
        )
        db.audit(
            conn,
            actor,
            f"renewal.{status}",
            "insurance_renewal_case",
            case_id,
            {"reference": case["reference"], "reason": clean_reason},
        )
        return _decorate(_case_row(conn, case_id), decided)


def decline_renewal_case(
    db: Database, *, actor: str, case_id: int, reason: str, decided_on: date | None = None
) -> Row:
    """Decline to renew: cover ends, by recorded choice."""
    return _decide_case(
        db, actor=actor, case_id=case_id, status="declined", reason=reason, decided_on=decided_on
    )


def lapse_renewal_case(
    db: Database, *, actor: str, case_id: int, reason: str, decided_on: date | None = None
) -> Row:
    """Mark an open case lapsed once its policy has expired."""
    return _decide_case(
        db, actor=actor, case_id=case_id, status="lapsed", reason=reason, decided_on=decided_on
    )


def cancel_renewal_case(
    db: Database, *, actor: str, case_id: int, reason: str, decided_on: date | None = None
) -> Row:
    """Cancel a case opened in error; the policy is untouched."""
    return _decide_case(
        db, actor=actor, case_id=case_id, status="cancelled", reason=reason, decided_on=decided_on
    )


def expiring_without_case(
    db: Database, *, as_of: date | None = None, within_days: int = 90
) -> list[Row]:
    """Active policies expiring soon with no open renewal case.

    The lapse-warning list: cover that will end with nobody
    working on its successor.
    """
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT p.* FROM insurance_policies p WHERE p.status = 'active'"
            " AND p.valid_to >= ? AND p.valid_to <= date(?, ?)"
            " AND NOT EXISTS (SELECT 1 FROM insurance_renewal_cases c"
            "   WHERE c.policy_id = p.id AND c.status = 'open')"
            " AND NOT EXISTS (SELECT 1 FROM insurance_policies q"
            "   WHERE q.kind = p.kind AND q.status = 'active' AND q.id != p.id"
            "   AND q.valid_from > p.valid_to)"
            " ORDER BY p.valid_to, p.id",
            (effective.isoformat(), effective.isoformat(), f"+{within_days} days"),
        )
    decorated = []
    for row in rows:
        row["state"] = policy_state(row, effective)
        row["days_remaining"] = (date.fromisoformat(str(row["valid_to"])) - effective).days
        decorated.append(row)
    return decorated
