"""Waiver certificate document: sold terms, premium, claims."""

from __future__ import annotations

from datetime import date

from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.money import format_money
from standfast.store import Database, Row
from standfast.waivers import get_waiver


def _cap(value: int | None) -> str:
    return format_money(value) if value is not None else "uncapped"


def waiver_document(db: Database, waiver_id: int, *, issued_on: date | None = None) -> Row:
    waiver = get_waiver(db, waiver_id)
    claim_rows = [
        [
            str(claim["reference"]),
            str(claim["claim_on"]),
            format_money(int(claim["damage_cents"])),
            format_money(int(claim["excess_applied_cents"])),
            format_money(int(claim["offset_cents"])),
            format_money(int(claim["customer_pays_cents"])),
        ]
        for claim in waiver["claims"]
    ]
    meta = meta_pairs(
        ("Waiver", waiver["reference"]),
        ("Product", f"{waiver['product_code']} {waiver['product_name']}"),
        ("Hire", waiver["hire_reference"]),
        ("Customer", waiver["customer_name"]),
        ("Status", waiver["status"]),
        ("Attached", f"{waiver['attached_on']} by {waiver['attached_by']}"),
        ("Rate (bp of hire value)", waiver["rate_bp"]),
        ("Excess", format_money(int(waiver["excess_cents"]))),
        ("Per-claim cap", _cap(waiver["cap_cents"])),
        ("Aggregate cap", _cap(waiver["aggregate_cap_cents"])),
        (
            "Aggregate remaining",
            _cap(waiver["aggregate_remaining_cents"])
            if waiver["aggregate_remaining_cents"] is not None
            else "uncapped",
        ),
    )
    return new_document(
        db,
        kind="waiver",
        title=f"Damage waiver {waiver['reference']}",
        reference=str(waiver["reference"]),
        party_name=str(waiver["customer_name"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            lines_section(
                "Cover",
                [
                    "Damage cover on the hire named above, on the"
                    " snapshotted terms shown. Excess applies first;"
                    " offsets are capped per claim and in aggregate."
                ],
            ),
            table_section(
                "Claims",
                ["Claim", "Date", "Damage", "Excess", "Offset", "Customer pays"],
                claim_rows,
            ),
        ],
        totals=[
            ("Hire value", int(waiver["hire_value_cents"])),
            ("Premium", int(waiver["premium_cents"])),
            ("Offsets to date", int(waiver["offset_total_cents"])),
        ],
        notes=notes_with("Terms snapshot at attachment; later product edits do not apply."),
    )
