"""Handover certificates: the signed change of hands.

Erecting a scaffold is not handing it over. A certificate records
who issued the structure, in what role, who received it, in what
role, and the state it was in at that moment: the scaffold tag
colour and the statutory inspection it rests on are snapshotted
at issue, so later reassessment never rewrites what was signed.

Issue is gated, never assumed:

* the hire must be live (reserved or on hire);
* the latest inspection on or before the issue date must exist
  and must not have failed, and its next due date must not have
  passed -- the certificate expires on that due date, tying its
  life to the inspection cycle;
* the derived tag colour must not be red, and a named tag, when
  given, must belong to the hire, still be active, and agree
  with the derived colour;
* issuer and receiver are different people, named with closed
  role vocabularies.

Revocation keeps the record and states the reason. Expiry is
derived from ``expires_on``; an issued certificate past that
date reads ``expired`` without anyone having to sweep it.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hire_lookup import hire_row
from standfast.references import assign_reference
from standfast.scaffold_tags import derive_tag_kind
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

HANDOVER_STATUSES = ("draft", "issued", "revoked")
ISSUER_ROLES = ("scaffolder", "supervisor", "inspector", "manager")
RECEIVER_ROLES = ("client", "principal_contractor", "site_manager", "tenant")

_SELECT = (
    "SELECT hc.*, h.reference AS hire_reference, h.status AS hire_status,"
    " c.name AS customer_name, t.reference AS tag_reference,"
    " t.label AS tag_label, t.current_kind AS tag_current_kind"
    " FROM handover_certificates hc"
    " JOIN hires h ON h.id = hc.hire_id"
    " JOIN customers c ON c.id = h.customer_id"
    " LEFT JOIN scaffold_tags t ON t.id = hc.tag_id"
)


def handover_row(conn: sqlite3.Connection, certificate_id: int) -> Row:
    return require_row(
        conn,
        _SELECT + " WHERE hc.id = ?",
        (certificate_id,),
        f"handover certificate {certificate_id} does not exist",
        code="handover_not_found",
    )


def _decorate(row: Row, as_of: date) -> Row:
    expires = row.get("expires_on")
    row["derived_status"] = (
        "expired"
        if row["status"] == "issued" and expires is not None and str(expires) < as_of.isoformat()
        else row["status"]
    )
    row["days_to_expiry"] = (
        (date.fromisoformat(str(expires)) - as_of).days if expires is not None else None
    )
    return row


def create_handover_draft(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    tag_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Open a draft certificate against a live hire."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        hire = hire_row(conn, hire_id)
        require_status(
            hire,
            ("reserved", "on_hire"),
            f"hire {hire['reference']} is {hire['status']}; handover needs a live hire",
            code="handover_hire_not_live",
        )
        if tag_id is not None:
            _require_tag(conn, tag_id, hire_id)
        cursor = conn.execute(
            "INSERT INTO handover_certificates"
            " (reference, hire_id, tag_id, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?)",
            (hire_id, tag_id, optional_text(notes, field="notes"), actor, db.now_iso()),
        )
        certificate_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "handover_certificates", certificate_id, "HOV")
        db.audit(
            conn,
            actor,
            "handover.draft",
            "handover_certificate",
            certificate_id,
            {"reference": reference, "hire": hire["reference"]},
        )
        return _decorate(handover_row(conn, certificate_id), date.today())


def _require_tag(conn: sqlite3.Connection, tag_id: int, hire_id: int) -> Row:
    tag = require_row(
        conn,
        "SELECT * FROM scaffold_tags WHERE id = ?",
        (tag_id,),
        f"scaffold tag {tag_id} does not exist",
        code="scaffold_tag_not_found",
    )
    if int(tag["hire_id"]) != hire_id:
        raise ValidationError(
            f"tag {tag['reference']} belongs to another hire",
            code="handover_tag_hire_mismatch",
        )
    if tag["status"] != "active":
        raise StateError(
            f"tag {tag['reference']} is {tag['status']}; handover needs an active tag",
            code="handover_tag_retired",
        )
    return tag


def get_handover(db: Database, certificate_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return _decorate(handover_row(conn, certificate_id), as_of or date.today())


def list_handovers(
    db: Database,
    *,
    status: str | None = None,
    hire_id: int | None = None,
    as_of: date | None = None,
) -> list[Row]:
    effective = as_of or date.today()
    rows = filtered_rows(
        db,
        _SELECT,
        filters={
            "hc.status = ?": choice_or_none(status, HANDOVER_STATUSES, field="handover status"),
            "hc.hire_id = ?": hire_id,
        },
        suffix=" ORDER BY hc.id DESC",
    )
    return [_decorate(row, effective) for row in rows]


def issue_handover(
    db: Database,
    *,
    actor: str,
    certificate_id: int,
    issuer_name: str,
    issuer_role: str,
    receiver_name: str,
    receiver_role: str,
    issued_on: date | None = None,
    accepted_on: date | None = None,
) -> Row:
    """Sign a draft over, gated on tag and inspection state."""
    actor = require_actor(actor)
    clean_issuer = require_text(issuer_name, field="issuer name")
    clean_receiver = require_text(receiver_name, field="receiver name")
    require_choice(issuer_role, ISSUER_ROLES, field="issuer role")
    require_choice(receiver_role, RECEIVER_ROLES, field="receiver role")
    if clean_issuer.casefold() == clean_receiver.casefold():
        raise ValidationError(
            "issuer and receiver must be different people",
            code="handover_same_signatory",
        )
    issued = issued_on or date.today()
    accepted = accepted_on or issued
    if accepted < issued:
        raise ValidationError(
            f"accepted date {accepted.isoformat()} is before issue {issued.isoformat()}",
            code="handover_accepted_before_issue",
        )
    with db.transaction() as conn:
        certificate = handover_row(conn, certificate_id)
        require_status(
            certificate,
            ("draft",),
            label="handover certificate",
            tail=" and cannot be issued",
            code="handover_transition_invalid",
        )
        hire_id = int(certificate["hire_id"])
        hire = hire_row(conn, hire_id)
        require_status(
            hire,
            ("reserved", "on_hire"),
            f"hire {hire['reference']} is {hire['status']}; handover needs a live hire",
            code="handover_hire_not_live",
        )
        inspection = fetch_one(
            conn,
            "SELECT * FROM inspections WHERE hire_id = ? AND inspected_on <= ?"
            " ORDER BY inspected_on DESC, id DESC LIMIT 1",
            (hire_id, issued.isoformat()),
        )
        if inspection is None:
            raise ConflictError(
                f"hire {hire['reference']} has no inspection on or before"
                f" {issued.isoformat()}; handover rests on an inspection",
                code="handover_no_inspection",
            )
        if inspection["result"] == "fail":
            raise ConflictError(
                f"latest inspection {inspection['inspected_on']} failed;"
                " a failed scaffold cannot be handed over",
                code="handover_inspection_failed",
            )
        if str(inspection["next_due_date"]) < issued.isoformat():
            raise ConflictError(
                f"inspection was due {inspection['next_due_date']}; re-inspect before handover",
                code="handover_inspection_overdue",
            )
        kind, reasons = derive_tag_kind(conn, hire_id, as_of=issued)
        if kind == "red":
            raise ConflictError(
                "scaffold is red-tagged do-not-use: " + "; ".join(reasons),
                code="handover_tag_red",
            )
        if certificate["tag_id"] is not None:
            tag = _require_tag(conn, int(certificate["tag_id"]), hire_id)
            if str(tag["current_kind"]) != kind:
                raise ConflictError(
                    f"tag {tag['reference']} reads {tag['current_kind']} but the"
                    f" record derives {kind}; reassess the tag first",
                    code="handover_tag_stale",
                )
        existing = fetch_one(
            conn,
            "SELECT reference FROM handover_certificates"
            " WHERE hire_id = ? AND status = 'issued' AND expires_on >= ?",
            (hire_id, issued.isoformat()),
        )
        if existing is not None:
            raise ConflictError(
                f"hire {hire['reference']} already holds live certificate {existing['reference']}",
                code="handover_already_issued",
            )
        conn.execute(
            "UPDATE handover_certificates SET status = 'issued', tag_kind = ?,"
            " inspection_id = ?, inspection_result = ?, issued_on = ?,"
            " issued_by = ?, issuer_name = ?, issuer_role = ?,"
            " receiver_name = ?, receiver_role = ?, accepted_on = ?,"
            " expires_on = ? WHERE id = ?",
            (
                kind,
                int(inspection["id"]),
                str(inspection["result"]),
                issued.isoformat(),
                actor,
                clean_issuer,
                issuer_role,
                clean_receiver,
                receiver_role,
                accepted.isoformat(),
                str(inspection["next_due_date"]),
                certificate_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "handover.issue",
            "handover_certificate",
            certificate_id,
            {
                "reference": certificate["reference"],
                "hire": hire["reference"],
                "tag_kind": kind,
                "expires_on": str(inspection["next_due_date"]),
            },
        )
        return _decorate(handover_row(conn, certificate_id), issued)


def revoke_handover(
    db: Database,
    *,
    actor: str,
    certificate_id: int,
    reason: str,
    revoked_on: date | None = None,
) -> Row:
    """Withdraw an issued certificate, reason recorded."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="revoke reason")
    revoked = revoked_on or date.today()
    with db.transaction() as conn:
        certificate = handover_row(conn, certificate_id)
        require_status(
            certificate,
            ("issued",),
            label="handover certificate",
            tail=" and cannot be revoked",
            code="handover_transition_invalid",
        )
        if revoked.isoformat() < str(certificate["issued_on"]):
            raise ValidationError(
                f"revoke date {revoked.isoformat()} is before issue {certificate['issued_on']}",
                code="handover_revoke_before_issue",
            )
        conn.execute(
            "UPDATE handover_certificates SET status = 'revoked', revoked_on = ?,"
            " revoked_by = ?, revoke_reason = ? WHERE id = ?",
            (revoked.isoformat(), actor, clean_reason, certificate_id),
        )
        db.audit(
            conn,
            actor,
            "handover.revoke",
            "handover_certificate",
            certificate_id,
            {"reference": certificate["reference"], "reason": clean_reason},
        )
        return _decorate(handover_row(conn, certificate_id), revoked)


def live_handover(db: Database, hire_id: int, *, as_of: date | None = None) -> Row:
    """The hire's live certificate, or a stated absence."""
    effective = as_of or date.today()
    with db.read() as conn:
        hire = hire_row(conn, hire_id)
        row = fetch_one(
            conn,
            _SELECT + " WHERE hc.hire_id = ? AND hc.status = 'issued' AND hc.expires_on >= ?"
            " ORDER BY hc.id DESC LIMIT 1",
            (hire_id, effective.isoformat()),
        )
    return {
        "hire_id": hire_id,
        "hire_reference": hire["reference"],
        "as_of": effective.isoformat(),
        "live": _decorate(row, effective) if row is not None else None,
    }


def handover_expiring(
    db: Database, *, as_of: date | None = None, within_days: int = 7
) -> list[Row]:
    """Issued certificates expiring within the window, soonest first."""
    if within_days < 0:
        raise ValidationError("within_days cannot be negative", code="within_days_invalid")
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            _SELECT + " WHERE hc.status = 'issued' AND hc.expires_on >= ?"
            " AND hc.expires_on <= date(?, '+' || ? || ' days')"
            " ORDER BY hc.expires_on, hc.id",
            (effective.isoformat(), effective.isoformat(), within_days),
        )
    return [_decorate(row, effective) for row in rows]


def handover_summary(db: Database, *, as_of: date | None = None) -> Row:
    """Certificate counts by derived state, plus uncovered hires.

    Derived states are counted as of the stated day, so an
    issued certificate past its inspection expiry counts as
    expired here exactly as it does on the certificate itself.
    On-hire hires with no live certificate are named by count:
    the gap a manager must close before relying on a handover.
    """
    effective = as_of or date.today()
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT"
            " (SELECT COUNT(*) FROM handover_certificates WHERE status = 'draft') AS draft,"
            " (SELECT COUNT(*) FROM handover_certificates WHERE status = 'issued'"
            "   AND expires_on >= ?) AS live,"
            " (SELECT COUNT(*) FROM handover_certificates WHERE status = 'issued'"
            "   AND expires_on < ?) AS expired,"
            " (SELECT COUNT(*) FROM handover_certificates WHERE status = 'revoked') AS revoked,"
            " (SELECT COUNT(*) FROM handover_certificates WHERE status = 'issued'"
            "   AND tag_kind = 'amber' AND expires_on >= ?) AS amber_live,"
            " (SELECT COUNT(*) FROM hires h WHERE h.status = 'on_hire'"
            "   AND NOT EXISTS (SELECT 1 FROM handover_certificates hc"
            "     WHERE hc.hire_id = h.id AND hc.status = 'issued'"
            "       AND hc.expires_on >= ?)) AS on_hire_without_live",
            (effective.isoformat(),) * 4,
        )
    assert row is not None
    return {"as_of": effective.isoformat(), **row}
