"""Hire returns: accounting for units coming back (or not).

Split from :mod:`standfast.hires` at the returns seam.
"""

from __future__ import annotations

from datetime import date

from standfast.billing import damage_charge, loss_charge
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hires import _hire_row, _lines
from standfast.store import Database, Row, fetch_one
from standfast.validate import require_actor, require_sku


def return_items(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    sku: str,
    returned: int = 0,
    damaged: int = 0,
    lost: int = 0,
    return_date: date | None = None,
) -> Row:
    """Account for units coming back (or not) on one hire line.

    Returns the updated line plus the damage/loss charges for this return
    and whether the hire is now fully accounted for (``off_hired``).
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    for field, value in (("returned", returned), ("damaged", damaged), ("lost", lost)):
        if value < 0:
            raise ValidationError(f"{field} quantity must not be negative", code="int_negative")
    if returned + damaged + lost == 0:
        raise ValidationError("a return must account for at least one unit", code="return_empty")
    with db.transaction() as conn:
        hire = _hire_row(conn, hire_id)
        if hire["status"] != "on_hire":
            raise StateError(
                f"hire {hire['reference']} is {hire['status']}; returns need an on-hire hire",
                code="hire_not_on_hire",
            )
        lines = _lines(conn, hire_id)
        line = next((x for x in lines if x["sku"] == clean_sku), None)
        if line is None:
            raise NotFoundError(
                f"hire {hire['reference']} has no line for {clean_sku}",
                code="hire_line_not_found",
            )
        accounted = returned + damaged + lost
        if accounted > int(line["outstanding"]):
            raise ConflictError(
                f"return accounts for {accounted} unit(s) of {clean_sku} but only "
                f"{line['outstanding']} are outstanding on {hire['reference']}",
                code="return_exceeds_outstanding",
            )
        conn.execute(
            "UPDATE hire_lines SET returned_quantity = returned_quantity + ?,"
            " damaged_quantity = damaged_quantity + ?, lost_quantity = lost_quantity + ?"
            " WHERE id = ?",
            (returned, damaged, lost, line["id"]),
        )
        if damaged or lost:
            conn.execute(
                "UPDATE components SET stock_damaged = stock_damaged + ?,"
                " stock_lost = stock_lost + ? WHERE id = ?",
                (damaged, lost, line["component_id"]),
            )
        charges = damage_charge(
            damaged_quantity=damaged,
            replacement_cost_cents=int(line["replacement_cost_cents"]),
        ) + loss_charge(
            lost_quantity=lost, replacement_cost_cents=int(line["replacement_cost_cents"])
        )
        remaining = fetch_one(
            conn,
            "SELECT COALESCE(SUM(quantity - returned_quantity - damaged_quantity"
            " - lost_quantity), 0) AS outstanding FROM hire_lines WHERE hire_id = ?",
            (hire_id,),
        )
        fully_returned = remaining is not None and int(remaining["outstanding"]) == 0
        if fully_returned:
            conn.execute(
                "UPDATE hires SET status = 'off_hired', actual_end_date = ? WHERE id = ?",
                ((return_date or date.today()).isoformat(), hire_id),
            )
        db.audit(
            conn,
            actor=actor,
            action="hire.return",
            entity_type="hire",
            entity_id=hire_id,
            detail={
                "sku": clean_sku,
                "returned": returned,
                "damaged": damaged,
                "lost": lost,
                "charges_cents": charges,
            },
        )
        updated = next(x for x in _lines(conn, hire_id) if x["sku"] == clean_sku)
    updated["charges_cents"] = charges
    updated["hire_status"] = "off_hired" if fully_returned else "on_hire"
    return updated
