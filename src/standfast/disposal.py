"""Disposal lots: gather, open for bids, record bids.

Nothing moves while a lot is draft or open. Assets stay in
service and components stay in stock until award (see
``disposal_award``), so cancelling or closing unsold returns
everything by doing nothing -- there is no compensating entry
to forget. Bids must beat the current highest active bid; a
withdrawn bid stops counting but stays on the record.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.assets import _asset_row
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    clean_email,
    optional_text,
    require_actor,
    require_positive_int,
    require_status,
    require_text,
)

LOT_STATUSES = ("draft", "open", "awarded", "unsold", "cancelled", "settled")
LIVE_LOT_STATUSES = ("draft", "open")


def lot_row(conn: sqlite3.Connection, lot_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM disposal_lots WHERE id = ?",
        (lot_id,),
        f"disposal lot {lot_id} does not exist",
        code="disposal_lot_not_found",
    )


def lot_items(conn: sqlite3.Connection, lot_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT i.*, a.reference AS asset_reference, c.sku AS component_sku"
        " FROM disposal_lot_items i"
        " LEFT JOIN assets a ON a.id = i.asset_id"
        " LEFT JOIN components c ON c.id = i.component_id"
        " WHERE i.lot_id = ? ORDER BY i.id",
        (lot_id,),
    )


def lot_bids(conn: sqlite3.Connection, lot_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT * FROM disposal_bids WHERE lot_id = ? ORDER BY amount_cents DESC, id",
        (lot_id,),
    )


def highest_bid(conn: sqlite3.Connection, lot_id: int) -> Row | None:
    return fetch_one(
        conn,
        "SELECT * FROM disposal_bids WHERE lot_id = ? AND status = 'active'"
        " ORDER BY amount_cents DESC, id LIMIT 1",
        (lot_id,),
    )


def _decorate(conn: sqlite3.Connection, lot: Row) -> Row:
    lot["items"] = lot_items(conn, int(lot["id"]))
    lot["bids"] = lot_bids(conn, int(lot["id"]))
    highest = highest_bid(conn, int(lot["id"]))
    lot["highest_bid"] = highest
    lot["reserve_met"] = bool(highest and int(highest["amount_cents"]) >= int(lot["reserve_cents"]))
    lot["items_book_value_cents"] = sum(int(item["book_value_cents"]) for item in lot["items"])
    return lot


def create_lot(
    db: Database,
    *,
    actor: str,
    title: str,
    reserve_cents: int = 0,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="lot title", max_length=200)
    require_non_negative_cents(reserve_cents, field="reserve price")
    with db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO disposal_lots (reference, title, reserve_cents, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?)",
            (clean_title, reserve_cents, optional_text(notes, field="notes"), actor, db.now_iso()),
        )
        lot_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "disposal_lots", lot_id, "LOT")
        db.audit(
            conn,
            actor,
            "disposal.create",
            "disposal_lot",
            lot_id,
            {"reference": reference, "title": clean_title, "reserve_cents": reserve_cents},
        )
        return _decorate(conn, lot_row(conn, lot_id))


def get_lot(db: Database, lot_id: int) -> Row:
    with db.read() as conn:
        lot = _decorate(conn, lot_row(conn, lot_id))
        entry = fetch_one(
            conn,
            "SELECT id, reference, entry_date FROM journal_entries WHERE source_key = ?",
            (f"disposal_lot:{lot_id}",),
        )
        lot["journal_entry"] = entry
        return lot


def list_lots(db: Database, *, status: str | None = None) -> list[Row]:
    rows = filtered_rows(
        db,
        "SELECT l.*, (SELECT COUNT(*) FROM disposal_lot_items i"
        "   WHERE i.lot_id = l.id) AS item_count,"
        " (SELECT MAX(b.amount_cents) FROM disposal_bids b"
        "   WHERE b.lot_id = l.id AND b.status = 'active') AS highest_bid_cents"
        " FROM disposal_lots l",
        filters={"l.status = ?": choice_or_none(status, LOT_STATUSES, field="lot status")},
        suffix=" ORDER BY l.id",
    )
    return rows


def _require_draft(lot: Row, action: str) -> None:
    require_status(
        lot,
        ("draft",),
        f"{lot['reference']} is {lot['status']}; {action} needs a draft lot",
        code="disposal_lot_state_invalid",
    )


def add_asset_item(db: Database, *, actor: str, lot_id: int, asset_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        _require_draft(lot, "adding items")
        asset = _asset_row(conn, asset_id)
        if asset["status"] != "in_service":
            raise StateError(
                f"asset {asset['reference']} is {asset['status']}; only in-service"
                " assets can be lotted",
                code="disposal_asset_state_invalid",
            )
        clash = fetch_one(
            conn,
            "SELECT l.reference FROM disposal_lot_items i"
            " JOIN disposal_lots l ON l.id = i.lot_id"
            " WHERE i.asset_id = ? AND l.status IN ('draft', 'open') AND l.id != ?",
            (asset_id, lot_id),
        )
        if clash is not None:
            raise ConflictError(
                f"asset {asset['reference']} is already in live lot {clash['reference']}",
                code="disposal_asset_lotted",
            )
        duplicate = fetch_one(
            conn,
            "SELECT id FROM disposal_lot_items WHERE lot_id = ? AND asset_id = ?",
            (lot_id, asset_id),
        )
        if duplicate is not None:
            raise ConflictError(
                f"asset {asset['reference']} is already in {lot['reference']}",
                code="disposal_item_duplicate",
            )
        cursor = conn.execute(
            "INSERT INTO disposal_lot_items (lot_id, asset_id, quantity, description,"
            " book_value_cents, cost_cents, accumulated_cents, created_at)"
            " VALUES (?, ?, 1, ?, ?, ?, ?, ?)",
            (
                lot_id,
                asset_id,
                f"{asset['reference']} {asset['name']}",
                int(asset["book_value_cents"]),
                int(asset["cost_cents"]),
                int(asset["accumulated_cents"]),
                db.now_iso(),
            ),
        )
        item_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "disposal.add_item",
            "disposal_lot",
            lot_id,
            {"item_id": item_id, "asset_id": asset_id, "reference": lot["reference"]},
        )
        return _decorate(conn, lot_row(conn, lot_id))


def component_headroom(conn: sqlite3.Connection, component_id: int, *, excluding_lot: int) -> int:
    """Owned-available units not already promised to a live lot."""
    row = fetch_one(
        conn,
        "SELECT owned_available FROM component_availability WHERE id = ?",
        (component_id,),
    )
    if row is None:
        raise NotFoundError(f"component {component_id} does not exist", code="component_not_found")
    promised = fetch_one(
        conn,
        "SELECT COALESCE(SUM(i.quantity), 0) AS qty FROM disposal_lot_items i"
        " JOIN disposal_lots l ON l.id = i.lot_id"
        " WHERE i.component_id = ? AND l.status IN ('draft', 'open') AND l.id != ?",
        (component_id, excluding_lot),
    )
    return int(row["owned_available"]) - int((promised or {}).get("qty") or 0)


def add_component_item(
    db: Database,
    *,
    actor: str,
    lot_id: int,
    component_id: int,
    quantity: int,
    book_value_cents: int = 0,
) -> Row:
    """Lot a component quantity at a stated book value.

    Components carry no per-unit book value in the register, so
    the operator states it (zero for scrap) rather than the
    system inventing one from replacement cost.
    """
    actor = require_actor(actor)
    require_positive_int(quantity, field="quantity")
    require_non_negative_cents(book_value_cents, field="book value")
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        _require_draft(lot, "adding items")
        component = fetch_one(conn, "SELECT * FROM components WHERE id = ?", (component_id,))
        if component is None:
            raise NotFoundError(
                f"component {component_id} does not exist", code="component_not_found"
            )
        headroom = component_headroom(conn, component_id, excluding_lot=lot_id)
        already = fetch_one(
            conn,
            "SELECT COALESCE(SUM(quantity), 0) AS qty FROM disposal_lot_items"
            " WHERE lot_id = ? AND component_id = ?",
            (lot_id, component_id),
        )
        if quantity + int((already or {}).get("qty") or 0) > headroom:
            raise StateError(
                f"{component['sku']}: {headroom} owned-available unit(s) not"
                f" promised to another live lot; cannot lot {quantity} more",
                code="disposal_component_unavailable",
            )
        cursor = conn.execute(
            "INSERT INTO disposal_lot_items (lot_id, component_id, quantity,"
            " description, book_value_cents, cost_cents, accumulated_cents,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (
                lot_id,
                component_id,
                quantity,
                f"{quantity} x {component['sku']} {component['name']}",
                book_value_cents,
                book_value_cents,
                db.now_iso(),
            ),
        )
        item_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "disposal.add_item",
            "disposal_lot",
            lot_id,
            {
                "item_id": item_id,
                "component_id": component_id,
                "quantity": quantity,
                "reference": lot["reference"],
            },
        )
        return _decorate(conn, lot_row(conn, lot_id))


def remove_item(db: Database, *, actor: str, lot_id: int, item_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        _require_draft(lot, "removing items")
        cursor = conn.execute(
            "DELETE FROM disposal_lot_items WHERE id = ? AND lot_id = ?",
            (item_id, lot_id),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"item {item_id} is not in {lot['reference']}",
                code="disposal_item_not_found",
            )
        db.audit(
            conn,
            actor,
            "disposal.remove_item",
            "disposal_lot",
            lot_id,
            {"item_id": item_id, "reference": lot["reference"]},
        )
        return _decorate(conn, lot_row(conn, lot_id))


def open_lot(db: Database, *, actor: str, lot_id: int, opens_on: date, closes_on: date) -> Row:
    actor = require_actor(actor)
    if closes_on < opens_on:
        raise ValidationError("lot closes before it opens", code="disposal_dates_invalid")
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        _require_draft(lot, "opening")
        items = lot_items(conn, lot_id)
        if not items:
            raise StateError(
                f"{lot['reference']} has no items; an empty lot cannot open",
                code="disposal_lot_empty",
            )
        conn.execute(
            "UPDATE disposal_lots SET status = 'open', opens_on = ?, closes_on = ? WHERE id = ?",
            (opens_on.isoformat(), closes_on.isoformat(), lot_id),
        )
        db.audit(
            conn,
            actor,
            "disposal.open",
            "disposal_lot",
            lot_id,
            {
                "reference": lot["reference"],
                "opens_on": opens_on.isoformat(),
                "closes_on": closes_on.isoformat(),
                "reserve_cents": int(lot["reserve_cents"]),
            },
        )
        return _decorate(conn, lot_row(conn, lot_id))


def cancel_lot(db: Database, *, actor: str, lot_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        require_status(
            lot,
            LIVE_LOT_STATUSES,
            f"{lot['reference']} is {lot['status']}; only a draft or open lot can cancel",
            code="disposal_lot_state_invalid",
        )
        conn.execute(
            "UPDATE disposal_lots SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, lot_id),
        )
        db.audit(
            conn,
            actor,
            "disposal.cancel",
            "disposal_lot",
            lot_id,
            {"reference": lot["reference"], "reason": clean_reason},
        )
        return _decorate(conn, lot_row(conn, lot_id))


def record_bid(
    db: Database,
    *,
    actor: str,
    lot_id: int,
    bidder_name: str,
    amount_cents: int,
    bid_on: date,
    bidder_email: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_bidder = require_text(bidder_name, field="bidder name", max_length=200)
    require_non_negative_cents(amount_cents, field="bid amount")
    if amount_cents == 0:
        raise ValidationError("a bid must be positive", code="disposal_bid_invalid")
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        require_status(
            lot,
            ("open",),
            f"{lot['reference']} is {lot['status']}; bids need an open lot",
            code="disposal_lot_state_invalid",
        )
        if not (str(lot["opens_on"]) <= bid_on.isoformat() <= str(lot["closes_on"])):
            raise ValidationError(
                f"bid date {bid_on.isoformat()} is outside the lot window"
                f" {lot['opens_on']}..{lot['closes_on']}",
                code="disposal_bid_outside_window",
            )
        highest = highest_bid(conn, lot_id)
        if highest is not None and amount_cents <= int(highest["amount_cents"]):
            raise ConflictError(
                f"bid {amount_cents} cents does not beat the current highest"
                f" {highest['amount_cents']} cents",
                code="disposal_bid_too_low",
            )
        cursor = conn.execute(
            "INSERT INTO disposal_bids (lot_id, bidder_name, bidder_email,"
            " amount_cents, bid_on, recorded_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                lot_id,
                clean_bidder,
                clean_email(bidder_email),
                amount_cents,
                bid_on.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        bid_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "disposal.bid",
            "disposal_lot",
            lot_id,
            {
                "reference": lot["reference"],
                "bid_id": bid_id,
                "bidder_name": clean_bidder,
                "amount_cents": amount_cents,
            },
        )
        return _decorate(conn, lot_row(conn, lot_id))


def withdraw_bid(db: Database, *, actor: str, bid_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="withdrawal reason")
    with db.transaction() as conn:
        bid = require_row(
            conn,
            "SELECT * FROM disposal_bids WHERE id = ?",
            (bid_id,),
            f"bid {bid_id} does not exist",
            code="disposal_bid_not_found",
        )
        lot = lot_row(conn, int(bid["lot_id"]))
        require_status(
            lot,
            ("open",),
            f"{lot['reference']} is {lot['status']}; bids withdraw only while open",
            code="disposal_lot_state_invalid",
        )
        require_status(
            bid,
            ("active",),
            f"bid {bid_id} is {bid['status']}; only an active bid withdraws",
            code="disposal_bid_state_invalid",
        )
        conn.execute(
            "UPDATE disposal_bids SET status = 'withdrawn', withdrawn_by = ?,"
            " withdrawn_reason = ? WHERE id = ?",
            (actor, clean_reason, bid_id),
        )
        db.audit(
            conn,
            actor,
            "disposal.withdraw_bid",
            "disposal_lot",
            int(bid["lot_id"]),
            {"reference": lot["reference"], "bid_id": bid_id, "reason": clean_reason},
        )
        return _decorate(conn, lot_row(conn, int(bid["lot_id"])))
