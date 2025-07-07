"""Disposal award, settlement, unsold close and relist.

Award is the one moment stock moves, and it moves atomically:
assets are disposed through the asset register (gain/loss per
asset from its allocated share of proceeds), component stock is
deducted, and the lot snapshots proceeds against book value.
Proceeds allocate by book value, largest remainder, so the
per-asset gains sum exactly to the lot gain. Settlement is
separate -- the money arriving is its own stated fact, and the
journal derives from settled lots only.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from standfast.assets import asset_row, dispose_asset
from standfast.disposal import (
    _decorate,
    add_asset_item,
    add_component_item,
    component_headroom,
    create_lot,
    highest_bid,
    lot_items,
    lot_row,
)
from standfast.errors import StateError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    require_actor,
    require_date_not_before,
    require_segregated,
    require_status,
    require_text,
)


def allocate_proceeds(proceeds_cents: int, book_values: list[int]) -> list[int]:
    """Split proceeds by book value, largest remainder, exact total.

    All-zero book values split equally. The allocation is stated
    on each item so per-asset gain/loss reconciles to the lot.
    """
    if not book_values:
        return []
    total_book = sum(book_values)
    if total_book == 0:
        shares = [Fraction(proceeds_cents, len(book_values))] * len(book_values)
    else:
        shares = [Fraction(proceeds_cents * value, total_book) for value in book_values]
    allocated = [int(share) for share in shares]
    remainder = proceeds_cents - sum(allocated)
    order = sorted(
        range(len(book_values)),
        key=lambda index: (-(shares[index] - allocated[index]), index),
    )
    for index in order[:remainder]:
        allocated[index] += 1
    return allocated


def award_lot(db: Database, *, actor: str, lot_id: int, awarded_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        require_status(
            lot,
            ("open",),
            f"{lot['reference']} is {lot['status']}; only an open lot can award",
            code="disposal_lot_state_invalid",
        )
        require_segregated(
            actor,
            lot["created_by"],
            f"{lot['reference']} was created by {actor}; award must be"
            " segregated from lot creation",
            code="disposal_award_segregation",
            error=StateError,
        )
        require_date_not_before(
            awarded_on,
            lot["closes_on"],
            f"award date {awarded_on.isoformat()} precedes the close {lot['closes_on']}",
            code="disposal_award_before_close",
        )
        winning = highest_bid(conn, lot_id)
        if winning is None:
            raise StateError(
                f"{lot['reference']} has no active bids; close it unsold instead",
                code="disposal_no_bids",
            )
        proceeds = int(winning["amount_cents"])
        if proceeds < int(lot["reserve_cents"]):
            raise StateError(
                f"highest bid {proceeds} cents is below the reserve"
                f" {lot['reserve_cents']} cents; close unsold or relist",
                code="disposal_reserve_not_met",
            )
        items = lot_items(conn, lot_id)
        # Refresh asset snapshots: depreciation may have posted
        # since the lot was drafted, and gain/loss must use the
        # book value at award.
        for item in items:
            if item["asset_id"] is not None:
                asset = asset_row(conn, int(item["asset_id"]))
                if asset["status"] != "in_service":
                    raise StateError(
                        f"asset {asset['reference']} is {asset['status']};"
                        " the lot cannot award over it",
                        code="disposal_asset_state_invalid",
                    )
                item["book_value_cents"] = int(asset["book_value_cents"])
                item["cost_cents"] = int(asset["cost_cents"])
                item["accumulated_cents"] = int(asset["accumulated_cents"])
            else:
                component_id = int(item["component_id"])
                headroom = component_headroom(conn, component_id, excluding_lot=lot_id)
                if int(item["quantity"]) > headroom:
                    raise StateError(
                        f"{item['description']}: only {headroom} unit(s) remain"
                        " owned-available; the lot cannot award",
                        code="disposal_component_unavailable",
                    )
                located = fetch_one(
                    conn,
                    "SELECT COALESCE(SUM(quantity), 0) AS qty"
                    " FROM component_locations WHERE component_id = ?",
                    (component_id,),
                )
                stock = fetch_one(
                    conn,
                    "SELECT stock_total, sku FROM components WHERE id = ?",
                    (component_id,),
                )
                remaining = int((stock or {})["stock_total"]) - int(item["quantity"])
                if int((located or {}).get("qty") or 0) > remaining:
                    raise StateError(
                        f"{(stock or {})['sku']}: located stock exceeds what would"
                        " remain owned after this sale; reconcile locations first",
                        code="disposal_location_reconcile",
                    )
        allocations = allocate_proceeds(proceeds, [int(item["book_value_cents"]) for item in items])
        for item, allocated in zip(items, allocations, strict=True):
            conn.execute(
                "UPDATE disposal_lot_items SET book_value_cents = ?, cost_cents = ?,"
                " accumulated_cents = ?, allocated_proceeds_cents = ? WHERE id = ?",
                (
                    int(item["book_value_cents"]),
                    int(item["cost_cents"]),
                    int(item["accumulated_cents"]),
                    allocated,
                    int(item["id"]),
                ),
            )
            if item["asset_id"] is not None:
                dispose_asset(
                    db,
                    actor=actor,
                    asset_id=int(item["asset_id"]),
                    disposed_on=awarded_on,
                    proceeds_cents=allocated,
                    reason=f"sold in disposal lot {lot['reference']}",
                )
            else:
                conn.execute(
                    "UPDATE components SET stock_total = stock_total - ? WHERE id = ?",
                    (int(item["quantity"]), int(item["component_id"])),
                )
        book_value = sum(int(item["book_value_cents"]) for item in items)
        cost = sum(int(item["cost_cents"]) for item in items)
        accumulated = sum(int(item["accumulated_cents"]) for item in items)
        gain_loss = proceeds - book_value
        conn.execute(
            "UPDATE disposal_lots SET status = 'awarded', awarded_bid_id = ?,"
            " awarded_by = ?, awarded_on = ?, proceeds_cents = ?,"
            " book_value_cents = ?, cost_cents = ?, accumulated_cents = ?,"
            " gain_loss_cents = ? WHERE id = ?",
            (
                int(winning["id"]),
                actor,
                awarded_on.isoformat(),
                proceeds,
                book_value,
                cost,
                accumulated,
                gain_loss,
                lot_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "disposal.award",
            "disposal_lot",
            lot_id,
            {
                "reference": lot["reference"],
                "bid_id": int(winning["id"]),
                "bidder_name": winning["bidder_name"],
                "proceeds_cents": proceeds,
                "book_value_cents": book_value,
                "gain_loss_cents": gain_loss,
            },
        )
        return _decorate(conn, lot_row(conn, lot_id))


def settle_lot(
    db: Database,
    *,
    actor: str,
    lot_id: int,
    settled_on: date,
    payment_reference: str,
) -> Row:
    actor = require_actor(actor)
    clean_reference = require_text(payment_reference, field="payment reference", max_length=100)
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        require_status(
            lot,
            ("awarded",),
            f"{lot['reference']} is {lot['status']}; only an awarded lot settles",
            code="disposal_lot_state_invalid",
        )
        require_date_not_before(
            settled_on,
            lot["awarded_on"],
            "settlement cannot predate the award",
            code="disposal_dates_invalid",
        )
        conn.execute(
            "UPDATE disposal_lots SET status = 'settled', settled_on = ?,"
            " settled_by = ?, payment_reference = ? WHERE id = ?",
            (settled_on.isoformat(), actor, clean_reference, lot_id),
        )
        db.audit(
            conn,
            actor,
            "disposal.settle",
            "disposal_lot",
            lot_id,
            {
                "reference": lot["reference"],
                "proceeds_cents": int(lot["proceeds_cents"] or 0),
                "payment_reference": clean_reference,
            },
        )
        return _decorate(conn, lot_row(conn, lot_id))


def close_unsold(db: Database, *, actor: str, lot_id: int, closed_on: date) -> Row:
    """Close with no sale; items return by never having moved."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        require_status(
            lot,
            ("open",),
            f"{lot['reference']} is {lot['status']}; only an open lot closes unsold",
            code="disposal_lot_state_invalid",
        )
        require_date_not_before(
            closed_on,
            lot["closes_on"],
            "the lot is still within its bidding window",
            code="disposal_close_before_window_end",
        )
        winning = highest_bid(conn, lot_id)
        if winning is not None and int(winning["amount_cents"]) >= int(lot["reserve_cents"]):
            raise StateError(
                f"highest bid {winning['amount_cents']} cents meets the reserve;"
                " award the lot instead of closing unsold",
                code="disposal_reserve_met",
            )
        conn.execute("UPDATE disposal_lots SET status = 'unsold' WHERE id = ?", (lot_id,))
        db.audit(
            conn,
            actor,
            "disposal.unsold",
            "disposal_lot",
            lot_id,
            {
                "reference": lot["reference"],
                "highest_bid_cents": int(winning["amount_cents"]) if winning else None,
                "reserve_cents": int(lot["reserve_cents"]),
                "items_returned": len(lot_items(conn, lot_id)),
            },
        )
        return _decorate(conn, lot_row(conn, lot_id))


def relist_lot(db: Database, *, actor: str, lot_id: int, reserve_cents: int | None = None) -> Row:
    """Clone an unsold/cancelled lot into a fresh draft.

    Items are revalidated on the way in; if an asset has since
    been disposed or stock has gone, the relist refuses whole
    rather than quietly dropping items.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        lot = lot_row(conn, lot_id)
        require_status(
            lot,
            ("unsold", "cancelled"),
            f"{lot['reference']} is {lot['status']}; only unsold or cancelled lots relist",
            code="disposal_lot_state_invalid",
        )
        items = lot_items(conn, lot_id)
        new_lot = create_lot(
            db,
            actor=actor,
            title=str(lot["title"]),
            reserve_cents=int(lot["reserve_cents"]) if reserve_cents is None else reserve_cents,
            notes=f"relisted from {lot['reference']}",
        )
        new_id = int(new_lot["id"])
        for item in items:
            if item["asset_id"] is not None:
                add_asset_item(db, actor=actor, lot_id=new_id, asset_id=int(item["asset_id"]))
            else:
                add_component_item(
                    db,
                    actor=actor,
                    lot_id=new_id,
                    component_id=int(item["component_id"]),
                    quantity=int(item["quantity"]),
                    book_value_cents=int(item["book_value_cents"]),
                )
        db.audit(
            conn,
            actor,
            "disposal.relist",
            "disposal_lot",
            new_id,
            {"from_reference": lot["reference"], "reference": new_lot["reference"]},
        )
        return _decorate(conn, lot_row(conn, new_id))


def disposal_report(db: Database, *, year: int | None = None) -> Row:
    """Lots by status with proceeds and gain/loss, exact cents."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT status, COUNT(*) AS lots,"
            " COALESCE(SUM(proceeds_cents), 0) AS proceeds_cents,"
            " COALESCE(SUM(book_value_cents), 0) AS book_value_cents,"
            " COALESCE(SUM(gain_loss_cents), 0) AS gain_loss_cents"
            " FROM disposal_lots"
            " WHERE (? IS NULL OR awarded_on IS NULL"
            "        OR substr(awarded_on, 1, 4) = ?)"
            " GROUP BY status ORDER BY status",
            (year, str(year) if year is not None else None),
        )
    sold = [row for row in rows if row["status"] in ("awarded", "settled")]
    return {
        "year": year,
        "by_status": rows,
        "sold_lots": sum(int(row["lots"]) for row in sold),
        "proceeds_cents": sum(int(row["proceeds_cents"]) for row in sold),
        "book_value_cents": sum(int(row["book_value_cents"]) for row in sold),
        "gain_loss_cents": sum(int(row["gain_loss_cents"]) for row in sold),
        "awaiting_settlement_cents": sum(
            int(row["proceeds_cents"]) for row in rows if row["status"] == "awarded"
        ),
    }


def disposal_ageing(db: Database, *, as_of: date) -> Row:
    """Open lots by time to close, and awarded lots awaiting money.

    An open lot past its close date with no award is a decision
    waiting; an awarded lot unsettled is money waiting. Both are
    named with exact amounts, never netted.
    """
    with db.read() as conn:
        open_lots = fetch_all(
            conn,
            "SELECT l.*, (SELECT MAX(b.amount_cents) FROM disposal_bids b"
            "   WHERE b.lot_id = l.id AND b.status = 'active') AS highest_bid_cents"
            " FROM disposal_lots l WHERE l.status = 'open'"
            " ORDER BY l.closes_on, l.id",
        )
        awarded = fetch_all(
            conn,
            "SELECT * FROM disposal_lots WHERE status = 'awarded' ORDER BY awarded_on, id",
        )
    for lot in open_lots:
        closes = date.fromisoformat(str(lot["closes_on"]))
        lot["days_to_close"] = (closes - as_of).days
        lot["state"] = "past_close" if closes < as_of else "bidding"
        lot["reserve_met"] = bool(
            lot["highest_bid_cents"] is not None
            and int(lot["highest_bid_cents"]) >= int(lot["reserve_cents"])
        )
    for lot in awarded:
        lot["days_since_award"] = (as_of - date.fromisoformat(str(lot["awarded_on"]))).days
    return {
        "as_of": as_of.isoformat(),
        "open_lots": open_lots,
        "past_close": sum(1 for lot in open_lots if lot["state"] == "past_close"),
        "awarded_unsettled": awarded,
        "awaiting_settlement_cents": sum(int(lot["proceeds_cents"] or 0) for lot in awarded),
        "exit_code": 1 if any(lot["state"] == "past_close" for lot in open_lots) else 0,
    }
