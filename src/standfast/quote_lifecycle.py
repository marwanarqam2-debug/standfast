"""Quote lifecycle transitions: send, accept, reject, expire.

Split from :mod:`standfast.quotes` (creation, lines, pricing) at the
state-machine seam. Every transition re-reads the quote inside its
write transaction and audits the change with the actor, so two
terminals cannot both accept the same quote. Validity is enforced
here: sending or accepting after ``valid_until`` is refused, and
expiry is an explicit transition so the record shows when the offer
lapsed.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import StateError, ValidationError
from standfast.quotes import _apply_transition, _quote_row, load_quote
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor


def send_quote(db: Database, *, actor: str, quote_id: int, sent_on: date | None = None) -> Row:
    """Send a draft quote: lines lock and validity starts running.

    An empty quote cannot be sent, and a quote whose validity has
    already run out cannot be sent either -- extend it by creating a
    fresh quote rather than sending a lapsed offer.
    """
    actor = require_actor(actor)
    sent = sent_on or date.today()
    with db.transaction() as conn:
        quote = load_quote(conn, quote_id)
        if quote["status"] != "draft":
            raise StateError(
                f"quote {quote['reference']} is {quote['status']} and cannot be sent",
                code="quote_transition_invalid",
            )
        if not quote["lines"]:
            raise ValidationError(
                f"quote {quote['reference']} has no lines to send", code="quote_no_lines"
            )
        if sent > date.fromisoformat(str(quote["valid_until"])):
            raise StateError(
                f"quote {quote['reference']} was valid until {quote['valid_until']}; "
                f"it cannot be sent on {sent.isoformat()}",
                code="quote_expired",
            )
        return _apply_transition(
            db,
            conn,
            actor=actor,
            quote_id=quote_id,
            action="quote.send",
            updates={"status": "sent", "sent_on": sent.isoformat()},
            detail={"sent_on": sent.isoformat(), "total_cents": quote["total_cents"]},
        )


def accept_quote(
    db: Database, *, actor: str, quote_id: int, accepted_on: date | None = None
) -> Row:
    """Accept a sent quote, provided validity has not run out.

    Acceptance on the ``valid_until`` date itself is in time; the day
    after is not, even if nobody has expired the quote yet. The priced
    lines are then frozen for conversion to a hire.
    """
    actor = require_actor(actor)
    accepted = accepted_on or date.today()
    with db.transaction() as conn:
        quote = _quote_row(conn, quote_id)
        if quote["status"] != "sent":
            raise StateError(
                f"quote {quote['reference']} is {quote['status']} and cannot be accepted",
                code="quote_transition_invalid",
            )
        if accepted < date.fromisoformat(str(quote["sent_on"])):
            raise ValidationError(
                f"acceptance date {accepted.isoformat()} is before the quote was "
                f"sent ({quote['sent_on']})",
                code="quote_date_before_sent",
            )
        if accepted > date.fromisoformat(str(quote["valid_until"])):
            raise StateError(
                f"quote {quote['reference']} was valid until {quote['valid_until']}; "
                f"acceptance on {accepted.isoformat()} is too late",
                code="quote_expired",
            )
        return _apply_transition(
            db,
            conn,
            actor=actor,
            quote_id=quote_id,
            action="quote.accept",
            updates={"status": "accepted", "accepted_on": accepted.isoformat()},
            detail={"accepted_on": accepted.isoformat()},
        )


def reject_quote(
    db: Database, *, actor: str, quote_id: int, rejected_on: date | None = None
) -> Row:
    """Reject a draft or sent quote; decided quotes cannot be rejected."""
    actor = require_actor(actor)
    rejected = rejected_on or date.today()
    with db.transaction() as conn:
        quote = _quote_row(conn, quote_id)
        if quote["status"] not in ("draft", "sent"):
            raise StateError(
                f"quote {quote['reference']} is {quote['status']} and cannot be rejected",
                code="quote_transition_invalid",
            )
        if quote["sent_on"] and rejected < date.fromisoformat(str(quote["sent_on"])):
            raise ValidationError(
                f"rejection date {rejected.isoformat()} is before the quote was "
                f"sent ({quote['sent_on']})",
                code="quote_date_before_sent",
            )
        return _apply_transition(
            db,
            conn,
            actor=actor,
            quote_id=quote_id,
            action="quote.reject",
            updates={"status": "rejected", "rejected_on": rejected.isoformat()},
            detail={"rejected_on": rejected.isoformat()},
        )


def expire_quote(db: Database, *, actor: str, quote_id: int, as_of: date | None = None) -> Row:
    """Expire a draft or sent quote whose validity has run out.

    A quote is still valid *on* its ``valid_until`` date, so expiry
    needs ``as_of`` strictly after it. Accepted quotes never expire --
    acceptance froze the offer -- and decided quotes stay decided.
    """
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        quote = _quote_row(conn, quote_id)
        if quote["status"] not in ("draft", "sent"):
            raise StateError(
                f"quote {quote['reference']} is {quote['status']} and cannot expire",
                code="quote_transition_invalid",
            )
        if effective <= date.fromisoformat(str(quote["valid_until"])):
            raise StateError(
                f"quote {quote['reference']} is valid until {quote['valid_until']}; "
                f"it has not expired on {effective.isoformat()}",
                code="quote_not_expired",
            )
        return _apply_transition(
            db,
            conn,
            actor=actor,
            quote_id=quote_id,
            action="quote.expire",
            updates={"status": "expired", "expired_on": effective.isoformat()},
            detail={"expired_on": effective.isoformat()},
        )


def expire_quotes(db: Database, *, actor: str, as_of: date | None = None) -> list[Row]:
    """Expire every draft/sent quote past validity, in one transaction.

    Returns the quotes expired by this sweep (possibly none), so a
    nightly job can report exactly what lapsed. Each expiry is audited
    individually, as if expired one by one.
    """
    actor = require_actor(actor)
    effective = as_of or date.today()
    expired: list[Row] = []
    with db.transaction() as conn:
        rows = fetch_all(
            conn,
            "SELECT id FROM quotes WHERE status IN ('draft', 'sent')"
            " AND valid_until < ? ORDER BY id",
            (effective.isoformat(),),
        )
        for row in rows:
            quote_id = int(row["id"])
            expired.append(
                _apply_transition(
                    db,
                    conn,
                    actor=actor,
                    quote_id=quote_id,
                    action="quote.expire",
                    updates={"status": "expired", "expired_on": effective.isoformat()},
                    detail={"expired_on": effective.isoformat(), "sweep": True},
                )
            )
    return expired
