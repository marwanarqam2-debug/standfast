"""Disposal lot document: the catalogue entry and sale record.

One document serves both ends of the sale: while the lot is open
it is the catalogue (items, reserve, bidding window); after
award it is the sale record (winning bid, proceeds against book
value, gain/loss, settlement). Figures are exact cents formatted
at the edge.
"""

from __future__ import annotations

from datetime import date

from standfast.disposal import get_lot
from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.money import format_money
from standfast.store import Database, Row


def disposal_lot_document(db: Database, lot_id: int, *, issued_on: date | None = None) -> Row:
    lot = get_lot(db, lot_id)
    item_rows = [
        [
            str(item["description"]),
            str(item["quantity"]),
            format_money(int(item["book_value_cents"])),
            (
                format_money(int(item["allocated_proceeds_cents"]))
                if item["allocated_proceeds_cents"] is not None
                else "-"
            ),
        ]
        for item in lot["items"]
    ]
    bid_rows = [
        [
            str(bid["bid_on"]),
            str(bid["bidder_name"]),
            format_money(int(bid["amount_cents"])),
            str(bid["status"]),
        ]
        for bid in lot["bids"]
    ]
    awarded = lot["status"] in ("awarded", "settled")
    settled = lot["status"] == "settled"
    meta = meta_pairs(
        ("Lot", lot["reference"]),
        ("Status", lot["status"]),
        ("Reserve", format_money(int(lot["reserve_cents"]))),
        ("Bidding window", f"{lot['opens_on'] or '-'} to {lot['closes_on'] or '-'}"),
        ("Items book value", format_money(int(lot["items_book_value_cents"]))),
        ("Awarded", f"{lot['awarded_on']} by {lot['awarded_by']}" if awarded else None),
        ("Settled", f"{lot['settled_on']} ({lot['payment_reference']})" if settled else None),
        (
            "Journal entry",
            lot["journal_entry"]["reference"] if settled and lot["journal_entry"] else None,
        ),
    )
    totals: list[tuple[str, int]] = (
        [
            ("Proceeds", int(lot["proceeds_cents"] or 0)),
            ("Book value", int(lot["book_value_cents"] or 0)),
            ("Gain/loss", int(lot["gain_loss_cents"] or 0)),
        ]
        if awarded
        else []
    )
    notes = notes_with(
        "Bids are recorded as received; the highest active bid at close"
        " wins if it meets the reserve.",
        "Award is segregated from lot creation.",
        "Closed unsold: items returned untouched and may be relisted."
        if lot["status"] == "unsold"
        else None,
    )
    return new_document(
        db,
        kind="disposal_lot",
        title=f"Disposal lot {lot['reference']}: {lot['title']}",
        reference=str(lot["reference"]),
        party_name="Disposal bidders",
        issued_on=issued_on,
        meta=meta,
        sections=[
            lines_section("Lot", [str(lot["title"])]),
            table_section(
                "Items",
                ["Description", "Qty", "Book value", "Allocated proceeds"],
                item_rows,
            ),
            table_section("Bids", ["Date", "Bidder", "Amount", "Status"], bid_rows),
        ],
        totals=totals,
        notes=notes,
    )
