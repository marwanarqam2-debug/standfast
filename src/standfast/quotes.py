"""Quotes: pricing a scaffold before it becomes a hire.

A quote is the commercial offer that precedes a hire contract::

    draft -> sent -> accepted -> converted (a draft hire now exists)
                  -> rejected
    draft/sent -> expired   (validity ran out)

Design decisions, explicit because quotes become contracts:

* **Lines price the hire period.** Component lines carry a quantity, a
  weekly rate and a number of weeks (defaulting to the quote's hire
  period); transport, erection, dismantle and manual lines are priced
  the same way with weeks defaulting to one, so a labour line is simply
  quantity x rate. Amounts are integer cents, tax is charged once on
  the subtotal rounded half up (as on invoices), and the deposit is
  reported on top of the total -- it is security held, not a discount,
  so ``total_due = total + deposit``.
* **Validity is enforced at acceptance, not just displayed.** A quote
  sent or accepted after ``valid_until`` is refused; expiring is an
  explicit transition so the record shows when the offer lapsed.
* **Conversion is atomic and once-only.** Converting an accepted quote
  creates the draft hire and its component lines and marks the quote
  converted in one transaction. A second conversion is a state error,
  and if any component has been retired since acceptance the whole
  conversion rolls back -- no half-created hire.
* **Manual lines do not become hire lines.** Transport and labour are
  priced on the quote but hold no stock; only component lines carry
  into the hire. They remain visible on the converted quote as the
  record of what was agreed.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from typing import Any

from standfast.billing import chargeable_weeks, tax_cents
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hires import add_line, create_hire, get_hire
from standfast.money import require_non_negative_cents
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_range,
    require_positive_int,
    require_sku,
    require_tax_rate_basis_points,
)

QUOTE_STATUSES = ("draft", "sent", "accepted", "rejected", "expired", "converted")
#: Line kinds a person adds by hand; component lines name a stocked SKU.
MANUAL_LINE_KINDS = ("transport", "erection", "dismantle", "manual")
LINE_KINDS = ("component", *MANUAL_LINE_KINDS)


def _quote_row(conn: sqlite3.Connection, quote_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT q.*, c.name AS customer_name, s.name AS site_name,"
        " h.reference AS converted_hire_reference"
        " FROM quotes q JOIN customers c ON c.id = q.customer_id"
        " LEFT JOIN sites s ON s.id = q.site_id"
        " LEFT JOIN hires h ON h.id = q.converted_hire_id WHERE q.id = ?",
        (quote_id,),
    )
    if row is None:
        raise NotFoundError(f"quote {quote_id} does not exist", code="quote_not_found")
    return _enrich(row)


def _enrich(row: Row) -> Row:
    """Derived fields: amount due including deposit, parsed design."""
    row["total_due_cents"] = int(row["total_cents"]) + int(row["deposit_cents"])
    design_json = row.pop("design_json", None)
    row["design"] = json.loads(str(design_json)) if design_json else None
    return row


def quote_lines(conn: sqlite3.Connection, quote_id: int) -> list[Row]:
    return fetch_all(conn, "SELECT * FROM quote_lines WHERE quote_id = ? ORDER BY id", (quote_id,))


def load_quote(conn: sqlite3.Connection, quote_id: int) -> Row:
    """One quote with its lines; shared with quote-from-design."""
    quote = _quote_row(conn, quote_id)
    quote["lines"] = quote_lines(conn, quote_id)
    return quote


def recompute_quote_totals(conn: sqlite3.Connection, quote_id: int) -> None:
    """Re-derive subtotal/tax/total from the lines, inside the caller's tx."""
    row = fetch_one(conn, "SELECT tax_rate_basis_points FROM quotes WHERE id = ?", (quote_id,))
    assert row is not None
    subtotal_row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(amount_cents), 0) AS subtotal FROM quote_lines WHERE quote_id = ?",
        (quote_id,),
    )
    assert subtotal_row is not None
    subtotal = int(subtotal_row["subtotal"])
    tax = tax_cents(subtotal, int(row["tax_rate_basis_points"]))
    conn.execute(
        "UPDATE quotes SET subtotal_cents = ?, tax_cents = ?, total_cents = ? WHERE id = ?",
        (subtotal, tax, subtotal + tax, quote_id),
    )


def create_quote(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    valid_until: date,
    hire_start_date: date,
    hire_end_date: date,
    site_id: int | None = None,
    deposit_cents: int = 0,
    tax_rate_basis_points: int = 0,
    notes: str | None = None,
    design: dict[str, Any] | None = None,
) -> Row:
    """Create a draft quote for a customer and hire period.

    The hire period fixes ``hire_weeks`` (weekly billing, one-week
    minimum) at quote time, so the priced weeks cannot drift if the
    period is later renegotiated -- that is a new quote. A closed
    customer cannot be quoted; an on-hold customer can, since a quote
    commits no stock and the hold may lift before acceptance.
    """
    actor = require_actor(actor)
    require_date_range(
        hire_start_date, hire_end_date, start_field="hire start date", end_field="hire end date"
    )
    require_non_negative_cents(deposit_cents, field="deposit")
    require_tax_rate_basis_points(tax_rate_basis_points)
    weeks = chargeable_weeks(hire_start_date, hire_end_date)
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if customer["status"] == "closed":
            raise ConflictError(
                f"customer {customer_id} is closed and cannot be quoted",
                code="customer_closed",
            )
        if site_id is not None:
            site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
            if site is None:
                raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
            if int(site["customer_id"]) != customer_id:
                raise ValidationError(
                    f"site {site_id} belongs to customer {site['customer_id']}, "
                    f"not customer {customer_id}",
                    code="site_customer_mismatch",
                )
        cursor = conn.execute(
            "INSERT INTO quotes (reference, customer_id, site_id, valid_until,"
            " hire_start_date, hire_end_date, hire_weeks, deposit_cents,"
            " tax_rate_basis_points, design_json, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                site_id,
                valid_until.isoformat(),
                hire_start_date.isoformat(),
                hire_end_date.isoformat(),
                weeks,
                deposit_cents,
                tax_rate_basis_points,
                json.dumps(design, sort_keys=True) if design is not None else None,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        quote_id = int(cursor.lastrowid or 0)
        reference = f"Q-{quote_id:06d}"
        conn.execute("UPDATE quotes SET reference = ? WHERE id = ?", (reference, quote_id))
        db.audit(
            conn,
            actor=actor,
            action="quote.create",
            entity_type="quote",
            entity_id=quote_id,
            detail={
                "reference": reference,
                "customer_id": customer_id,
                "valid_until": valid_until.isoformat(),
                "hire_weeks": weeks,
                "from_design": design is not None,
            },
        )
        return load_quote(conn, quote_id)


def get_quote(db: Database, quote_id: int) -> Row:
    with db.read() as conn:
        return load_quote(conn, quote_id)


def list_quotes(
    db: Database, *, status: str | None = None, customer_id: int | None = None
) -> list[Row]:
    """Quotes in reference order, with line counts but not the lines."""
    if status is not None and status not in QUOTE_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(QUOTE_STATUSES)}", code="status_invalid"
        )
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT q.*, c.name AS customer_name, s.name AS site_name,"
            " h.reference AS converted_hire_reference,"
            " (SELECT COUNT(*) FROM quote_lines ql WHERE ql.quote_id = q.id) AS line_count"
            " FROM quotes q JOIN customers c ON c.id = q.customer_id"
            " LEFT JOIN sites s ON s.id = q.site_id"
            " LEFT JOIN hires h ON h.id = q.converted_hire_id"
            " WHERE (? IS NULL OR q.status = ?)"
            " AND (? IS NULL OR q.customer_id = ?) ORDER BY q.id",
            (status, status, customer_id, customer_id),
        )
    return [_enrich(row) for row in rows]


def _draft_quote(conn: sqlite3.Connection, quote_id: int) -> Row:
    quote = _quote_row(conn, quote_id)
    if quote["status"] != "draft":
        raise StateError(
            f"quote {quote['reference']} is {quote['status']}; its lines are locked",
            code="quote_lines_locked",
        )
    return quote


def add_quote_line(
    db: Database,
    *,
    actor: str,
    quote_id: int,
    kind: str = "component",
    sku: str | None = None,
    description: str | None = None,
    quantity: int,
    weekly_rate_cents: int | None = None,
    weeks: int | None = None,
) -> Row:
    """Add a priced line to a draft quote and return the whole quote.

    Component lines name a catalogue SKU; the rate defaults to the
    catalogue weekly rate and weeks to the quote's hire period, and
    both are snapshotted onto the line so later catalogue changes do
    not reprice an offer already made. Transport, erection, dismantle
    and manual lines need a description and an explicit rate, with
    weeks defaulting to one (a one-off charge). Mixing the two shapes
    -- a SKU on a labour line, no SKU on a component line -- is refused
    rather than guessed at.
    """
    actor = require_actor(actor)
    clean_kind = kind.strip().lower()
    if clean_kind not in LINE_KINDS:
        raise ValidationError(
            f"line kind must be one of {', '.join(LINE_KINDS)}: {kind!r}",
            code="quote_line_kind_invalid",
        )
    require_positive_int(quantity, field="quantity")
    if weeks is not None:
        require_positive_int(weeks, field="weeks")
    if weekly_rate_cents is not None:
        require_non_negative_cents(weekly_rate_cents, field="weekly rate")
    clean_description = optional_text(description, field="line description")
    with db.transaction() as conn:
        quote = _draft_quote(conn, quote_id)
        component_id: int | None = None
        clean_sku: str | None = None
        if clean_kind == "component":
            if sku is None:
                raise ValidationError(
                    "a component line needs a sku", code="quote_line_sku_required"
                )
            clean_sku = require_sku(sku)
            component = fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (clean_sku,))
            if component is None:
                raise NotFoundError(
                    f"component {clean_sku} does not exist", code="component_not_found"
                )
            if component["status"] != "active":
                raise ConflictError(
                    f"component {clean_sku} is retired and cannot be quoted",
                    code="component_retired",
                )
            component_id = int(component["id"])
            rate = (
                weekly_rate_cents
                if weekly_rate_cents is not None
                else int(component["weekly_hire_rate_cents"])
            )
            line_weeks = weeks if weeks is not None else int(quote["hire_weeks"])
            line_description = clean_description or str(component["name"])
        else:
            if sku is not None:
                raise ValidationError(
                    f"a {clean_kind} line cannot name a component sku; "
                    "use kind 'component' for stocked items",
                    code="quote_line_sku_not_allowed",
                )
            if clean_description is None:
                raise ValidationError(
                    f"a {clean_kind} line needs a description",
                    code="quote_line_description_required",
                )
            if weekly_rate_cents is None:
                raise ValidationError(
                    f"a {clean_kind} line needs an explicit rate",
                    code="quote_line_rate_required",
                )
            rate = weekly_rate_cents
            line_weeks = weeks if weeks is not None else 1
            line_description = clean_description
        cursor = conn.execute(
            "INSERT INTO quote_lines (quote_id, component_id, kind, sku, description,"
            " quantity, weeks, weekly_rate_cents, amount_cents, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                quote_id,
                component_id,
                clean_kind,
                clean_sku,
                line_description,
                quantity,
                line_weeks,
                rate,
                quantity * line_weeks * rate,
                db.now_iso(),
            ),
        )
        line_id = int(cursor.lastrowid or 0)
        recompute_quote_totals(conn, quote_id)
        updated = load_quote(conn, quote_id)
        db.audit(
            conn,
            actor=actor,
            action="quote.line_add",
            entity_type="quote",
            entity_id=quote_id,
            detail={
                "line_id": line_id,
                "kind": clean_kind,
                "sku": clean_sku,
                "quantity": quantity,
                "weeks": line_weeks,
                "weekly_rate_cents": rate,
            },
        )
        return updated


def remove_quote_line(db: Database, *, actor: str, quote_id: int, line_id: int) -> Row:
    """Remove a line from a draft quote; sent lines are locked."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        _draft_quote(conn, quote_id)
        cursor = conn.execute(
            "DELETE FROM quote_lines WHERE id = ? AND quote_id = ?", (line_id, quote_id)
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"quote {quote_id} has no line {line_id}", code="quote_line_not_found"
            )
        recompute_quote_totals(conn, quote_id)
        updated = load_quote(conn, quote_id)
        db.audit(
            conn,
            actor=actor,
            action="quote.line_remove",
            entity_type="quote",
            entity_id=quote_id,
            detail={"line_id": line_id},
        )
        return updated


def _apply_transition(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    quote_id: int,
    action: str,
    updates: dict[str, object],
    detail: dict[str, object],
) -> Row:
    """Apply a status update plus audit row; caller holds the transaction
    and has re-read the quote inside it, so two terminals cannot both
    accept (or send, or convert) the same quote."""
    assignments = ", ".join(f"{column} = ?" for column in updates)
    conn.execute(
        f"UPDATE quotes SET {assignments} WHERE id = ?",  # noqa: S608 - fixed columns
        (*updates.values(), quote_id),
    )
    updated = load_quote(conn, quote_id)
    db.audit(
        conn,
        actor=actor,
        action=action,
        entity_type="quote",
        entity_id=quote_id,
        detail={"reference": updated["reference"], **detail},
    )
    return updated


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


def convert_quote(
    db: Database, *, actor: str, quote_id: int, converted_on: date | None = None
) -> Row:
    """Convert an accepted quote into a draft hire, atomically.

    The hire takes the quote's customer, site, period and deposit, and
    one hire line per quoted component at the quoted weekly rate
    (duplicate component lines aggregate, provided they agree on rate
    and weeks). Transport and labour lines stay on the quote as the
    agreed record; they hold no stock and do not become hire lines.
    Everything -- hire, lines, quote status, audit rows -- commits or
    rolls back together: if a component was retired after acceptance,
    no hire is left behind and the quote stays accepted. Converting
    twice is a state error. The hire is a *draft*: reserving it still
    runs the stock and credit checks, exactly as for a hand-made hire.
    """
    actor = require_actor(actor)
    converted = converted_on or date.today()
    with db.transaction() as conn:
        quote = load_quote(conn, quote_id)
        if quote["status"] != "accepted":
            raise StateError(
                f"quote {quote['reference']} is {quote['status']} and cannot be converted; "
                "only an accepted quote becomes a hire",
                code="quote_transition_invalid",
            )
        if converted < date.fromisoformat(str(quote["accepted_on"])):
            raise ValidationError(
                f"conversion date {converted.isoformat()} is before acceptance "
                f"({quote['accepted_on']})",
                code="quote_date_before_accepted",
            )
        component_lines = [line for line in quote["lines"] if line["kind"] == "component"]
        if not component_lines:
            raise ValidationError(
                f"quote {quote['reference']} has no component lines to hire",
                code="quote_no_component_lines",
            )
        aggregated: dict[str, dict[str, int]] = {}
        for line in component_lines:
            sku = str(line["sku"])
            if int(line["weeks"]) != int(quote["hire_weeks"]):
                raise ConflictError(
                    f"line for {sku} is priced for {line['weeks']} week(s) but the "
                    f"hire period is {quote['hire_weeks']} week(s); converting would "
                    "change the agreed price",
                    code="quote_conversion_weeks_mismatch",
                )
            existing = aggregated.get(sku)
            if existing is None:
                aggregated[sku] = {
                    "quantity": int(line["quantity"]),
                    "weekly_rate_cents": int(line["weekly_rate_cents"]),
                }
            elif existing["weekly_rate_cents"] != int(line["weekly_rate_cents"]):
                raise ConflictError(
                    f"quote {quote['reference']} prices {sku} at two different "
                    "weekly rates; converting would change the agreed price",
                    code="quote_conversion_rate_conflict",
                )
            else:
                existing["quantity"] += int(line["quantity"])
        hire = create_hire(
            db,
            actor=actor,
            customer_id=int(quote["customer_id"]),
            site_id=int(quote["site_id"]) if quote["site_id"] is not None else None,
            start_date=date.fromisoformat(str(quote["hire_start_date"])),
            expected_end_date=date.fromisoformat(str(quote["hire_end_date"])),
            deposit_cents=int(quote["deposit_cents"]),
            notes=f"Converted from quote {quote['reference']}",
        )
        hire_id = int(hire["id"])
        for sku in sorted(aggregated):
            add_line(
                db,
                actor=actor,
                hire_id=hire_id,
                sku=sku,
                quantity=aggregated[sku]["quantity"],
                weekly_rate_cents=aggregated[sku]["weekly_rate_cents"],
            )
        updated = _apply_transition(
            db,
            conn,
            actor=actor,
            quote_id=quote_id,
            action="quote.convert",
            updates={
                "status": "converted",
                "converted_on": converted.isoformat(),
                "converted_hire_id": hire_id,
            },
            detail={
                "converted_on": converted.isoformat(),
                "hire_id": hire_id,
                "hire_reference": hire["reference"],
            },
        )
    # Read the hire back after commit: a separate read connection cannot
    # see the uncommitted hire inside the conversion transaction.
    updated["hire"] = get_hire(db, hire_id)
    return updated


def conversion_report(db: Database) -> Row:
    """Quote funnel: how many quotes are accepted and become hires.

    Definitions, stated so the percentages can be trusted:

    * ``decided`` quotes are accepted, converted, rejected or expired --
      every quote the customer (or the calendar) has answered. Drafts
      and still-sent quotes are undecided and excluded from rates.
    * ``acceptance_rate_percent`` is accepted-or-converted over decided:
      of the quotes that got an answer, how many were yes.
    * ``conversion_rate_percent`` is converted over accepted-or-converted:
      of the quotes customers accepted, how many became hires.
    * Values are quote totals (excluding deposit) in cents. A rate with
      a zero denominator is ``None``, never a fabricated zero.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT status, COUNT(*) AS n, COALESCE(SUM(total_cents), 0) AS value"
            " FROM quotes GROUP BY status",
        )
    by_status = {status: 0 for status in QUOTE_STATUSES}
    value_by_status = {status: 0 for status in QUOTE_STATUSES}
    for row in rows:
        by_status[str(row["status"])] = int(row["n"])
        value_by_status[str(row["status"])] = int(row["value"])
    accepted_or_converted = by_status["accepted"] + by_status["converted"]
    decided = accepted_or_converted + by_status["rejected"] + by_status["expired"]

    def rate(numerator: int, denominator: int) -> float | None:
        return round(100.0 * numerator / denominator, 1) if denominator else None

    return {
        "quotes_total": sum(by_status.values()),
        "by_status": by_status,
        "decided": decided,
        "accepted_or_converted": accepted_or_converted,
        "converted": by_status["converted"],
        "acceptance_rate_percent": rate(accepted_or_converted, decided),
        "conversion_rate_percent": rate(by_status["converted"], accepted_or_converted),
        "quoted_value_cents": sum(value_by_status.values()),
        "accepted_value_cents": value_by_status["accepted"] + value_by_status["converted"],
        "converted_value_cents": value_by_status["converted"],
    }
