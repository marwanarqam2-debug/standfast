"""Dispute document: the contested amount and its evidence trail.

Issued to the customer or filed with the account: what is
contested, on which invoice or hire, what evidence was recorded,
and how it was resolved. The amount is exact cents formatted at
the edge, like every other document.
"""

from __future__ import annotations

from datetime import date

from standfast.disputes import get_dispute
from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.money import format_money
from standfast.store import Database, Row


def dispute_document(db: Database, dispute_id: int, *, issued_on: date | None = None) -> Row:
    dispute = get_dispute(db, dispute_id)
    evidence_rows = [
        [str(row["recorded_at"])[:10], str(row["kind"]), str(row["body"]), str(row["recorded_by"])]
        for row in dispute["evidence"]
    ]
    notes = notes_with(
        "Dunning for the linked invoice pauses while this dispute is open or under review.",
        f"Resolved {dispute['resolved_on']} by {dispute['resolved_by']} as {dispute['status']}."
        if dispute["resolved_on"]
        else None,
    )
    return new_document(
        db,
        kind="dispute",
        title=f"Dispute {dispute['reference']}",
        reference=str(dispute["reference"]),
        party_name=str(dispute["customer_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Dispute", dispute["reference"]),
            ("Status", dispute["status"]),
            ("Amount contested", format_money(int(dispute["amount_cents"]))),
            ("Invoice", dispute["invoice_reference"] or "-"),
            ("Hire", dispute["hire_reference"] or "-"),
            ("Opened", f"{dispute['opened_on']} by {dispute['opened_by']}"),
        ),
        sections=[
            lines_section("Reason", [str(dispute["reason"])]),
            table_section(
                "Evidence",
                ["Recorded", "Kind", "Detail", "By"],
                evidence_rows,
            ),
        ],
        notes=notes,
    )
