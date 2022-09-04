"""Hire extensions and variations.

A live hire changes: the customer keeps the scaffold longer, needs
more boards, or sends a line back early. Variations are explicit,
audited operations -- never silent edits:

* **Extend** moves ``expected_end_date`` later (draft, reserved or
  on-hire). Availability in Standfast is committed by status, not by
  date window, so an extension cannot double-promise stock; what it
  can do is grow the hire's value past the customer's credit limit,
  so reserved/on-hire extensions re-run the credit check exactly as
  reservation does. Shortening is refused here: early return is
  accounted by returns plus :func:`early_offhire_credit`.
* **Vary line quantity** on a draft or reserved hire. Increases on a
  reserved hire must be available now; decreases never go below
  what is already accounted (returned/damaged/lost). Removing a
  reserved line frees its commitment immediately.
* **Early off-hire credit** is a calculation, not a posting: whole
  chargeable weeks saved by finishing early, valued at the
  snapshotted line rates. The one-week minimum still applies, so
  finishing inside the first week credits nothing. Applying the
  credit is a credit note against the invoice, by a human.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.billing import chargeable_weeks, quote_hire
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hires import _hire_row, _lines, get_hire
from standfast.receivables import outstanding_balance_cents
from standfast.store import Database, Row, fetch_one
from standfast.validate import require_actor, require_sku, require_text


def _credit_check(conn: sqlite3.Connection, hire: Row, *, end: date) -> None:
    customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (hire["customer_id"],))
    assert customer is not None
    credit_limit = int(customer["credit_limit_cents"])
    if credit_limit <= 0:
        return
    lines = _lines(conn, int(hire["id"]))
    if not lines:
        return
    quote = quote_hire(
        [(str(x["sku"]), int(x["quantity"]), int(x["weekly_rate_cents"])) for x in lines],
        start=date.fromisoformat(str(hire["start_date"])),
        end=end,
        deposit_cents=int(hire["deposit_cents"]),
    )
    outstanding = outstanding_balance_cents(conn, int(hire["customer_id"]))
    if quote.hire_total_cents + outstanding > credit_limit:
        raise ConflictError(
            f"hire value {quote.hire_total_cents} cents plus unpaid invoice "
            f"balance {outstanding} cents exceeds customer credit "
            f"limit {credit_limit} cents",
            code="credit_limit_exceeded",
        )


def extend_hire(
    db: Database, *, actor: str, hire_id: int, new_expected_end: date, reason: str
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reason")
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        if hire["status"] not in ("draft", "reserved", "on_hire"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']} and cannot be extended",
                code="hire_extend_locked",
            )
        current_end = date.fromisoformat(str(hire["expected_end_date"]))
        if new_expected_end <= current_end:
            raise ValidationError(
                f"new expected end {new_expected_end} must be after current "
                f"expected end {current_end}; shortening is an early return, "
                "not an extension",
                code="hire_extension_not_later",
            )
        if hire["status"] in ("reserved", "on_hire"):
            _credit_check(conn, hire, end=new_expected_end)
        conn.execute(
            "UPDATE hires SET expected_end_date = ? WHERE id = ?",
            (new_expected_end.isoformat(), hire_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="hire.extend",
            entity_type="hire",
            entity_id=hire_id,
            detail={
                "reference": hire["reference"],
                "from": current_end.isoformat(),
                "to": new_expected_end.isoformat(),
                "reason": clean_reason,
            },
        )
    return get_hire(db, hire_id)


def vary_line_quantity(
    db: Database, *, actor: str, hire_id: int, sku: str, quantity: int, reason: str
) -> Row:
    """Set a line's quantity on a draft/reserved hire (0 removes it)."""
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    clean_reason = require_text(reason, field="reason")
    if quantity < 0:
        raise ValidationError("quantity must not be negative", code="int_negative")
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        if hire["status"] not in ("draft", "reserved"):
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; lines can only "
                "vary while draft or reserved",
                code="hire_lines_locked",
            )
        lines = _lines(conn, hire_id)
        line = next((x for x in lines if x["sku"] == clean_sku), None)
        if line is None:
            raise NotFoundError(
                f"hire {hire['reference']} has no line for {clean_sku}",
                code="hire_line_not_found",
            )
        accounted = (
            int(line["returned_quantity"])
            + int(line["damaged_quantity"])
            + int(line["lost_quantity"])
        )
        if quantity < accounted:
            raise ConflictError(
                f"quantity {quantity} is below the {accounted} unit(s) already "
                f"accounted on {clean_sku}",
                code="hire_variation_below_accounted",
            )
        increase = quantity - int(line["quantity"])
        if hire["status"] == "reserved" and increase > 0:
            component = fetch_one(
                conn,
                "SELECT * FROM component_availability WHERE id = ?",
                (line["component_id"],),
            )
            assert component is not None
            if increase > int(component["available"]):
                raise ConflictError(
                    f"only {component['available']} unit(s) of {clean_sku} are "
                    f"available, {increase} more requested",
                    code="insufficient_stock",
                )
        if quantity == 0:
            conn.execute("DELETE FROM hire_lines WHERE id = ?", (line["id"],))
        else:
            conn.execute("UPDATE hire_lines SET quantity = ? WHERE id = ?", (quantity, line["id"]))
        if hire["status"] == "reserved" and increase > 0:
            # After the update, inside the transaction: a credit
            # failure rolls the variation back with it.
            _credit_check(conn, hire, end=date.fromisoformat(str(hire["expected_end_date"])))
        db.audit(
            conn,
            actor=actor,
            action="hire.variation",
            entity_type="hire",
            entity_id=hire_id,
            detail={
                "sku": clean_sku,
                "from_quantity": int(line["quantity"]),
                "to_quantity": quantity,
                "reason": clean_reason,
            },
        )
    return get_hire(db, hire_id)


def early_offhire_credit(db: Database, *, hire_id: int, actual_end: date) -> Row:
    """Weeks and cents credited by finishing before the expected end.

    Chargeable weeks are recomputed for the actual period with the
    one-week minimum; only whole weeks saved credit, at snapshotted
    rates. Finishing on or after the expected end credits zero --
    overrun is billed by invoicing the actual period, not here.
    """
    hire = get_hire(db, hire_id)
    start = date.fromisoformat(str(hire["start_date"]))
    expected_end = date.fromisoformat(str(hire["expected_end_date"]))
    if actual_end < start:
        raise ValidationError(
            f"actual end {actual_end} is before hire start {start}",
            code="hire_actual_end_before_start",
        )
    expected_weeks = chargeable_weeks(start, expected_end)
    actual_weeks = chargeable_weeks(start, actual_end)
    weeks_saved = max(0, expected_weeks - actual_weeks)
    lines: list[Row] = [
        {
            "sku": line["sku"],
            "quantity": int(line["quantity"]),
            "weekly_rate_cents": int(line["weekly_rate_cents"]),
            "credit_cents": weeks_saved * int(line["quantity"]) * int(line["weekly_rate_cents"]),
        }
        for line in hire["lines"]
    ]
    return {
        "hire_id": hire_id,
        "reference": hire["reference"],
        "start_date": hire["start_date"],
        "expected_end_date": hire["expected_end_date"],
        "actual_end_date": actual_end.isoformat(),
        "expected_weeks": expected_weeks,
        "actual_weeks": actual_weeks,
        "weeks_saved": weeks_saved,
        "credit_cents": sum(int(line["credit_cents"]) for line in lines),
        "lines": lines,
    }


def variation_history(db: Database, *, hire_id: int) -> list[Row]:
    """Audit rows for extensions and line variations on one hire."""
    with db.read() as conn:
        _hire_row(conn, hire_id)
        rows = conn.execute(
            "SELECT id, actor, action, detail, created_at FROM audit_log"
            " WHERE entity_type = 'hire' AND entity_id = ?"
            " AND action IN ('hire.extend', 'hire.variation', 'hire.line_add',"
            " 'hire.line_remove') ORDER BY id",
            (hire_id,),
        ).fetchall()
    return [dict(row) for row in rows]
