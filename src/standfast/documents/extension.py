"""Hire extension request document.

The document states both rates the decision saw: the snapshotted
weekly total an applied extension bills at, and the re-resolved
weekly total from today's price lists. Printing only the charge
would hide which rate produced it.
"""

from __future__ import annotations

from datetime import date

from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.extensions import get_extension_request
from standfast.money import format_money
from standfast.store import Database, Row


def extension_request_document(
    db: Database, request_id: int, *, issued_on: date | None = None
) -> Row:
    """One extension request: ask, decision, pricing and rechecks."""
    as_of = issued_on or date.today()
    request = get_extension_request(db, request_id, as_of=as_of)
    variance = request["rate_variance_bp"]
    return new_document(
        db,
        kind="extension_request",
        title=f"Hire extension request {request['reference']}",
        reference=str(request["reference"]),
        party_name=str(request["customer_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Request", request["reference"]),
            ("Hire", request["hire_reference"]),
            ("Customer", request["customer_name"]),
            ("Requested by", request["requested_by"]),
            ("Recorded by", request["recorded_by"]),
            ("Requested on", request["requested_on"]),
            ("Current expected end", request["current_expected_end"]),
            ("Requested end", request["requested_end"]),
            ("Expires on", request["expires_on"]),
            ("Status", request["derived_status"]),
            ("Decided by", request["decided_by"]),
            ("Decided on", request["decided_on"]),
            ("Applied by", request["applied_by"]),
            ("Applied on", request["applied_on"]),
        ),
        sections=[
            lines_section("Reason", [str(request["reason"])]),
            table_section(
                "Pricing",
                ["Basis", "Weekly total", "Extra weeks", "Extension charge"],
                [
                    [
                        "Snapshotted hire line rates (billed if applied)",
                        format_money(int(request["weekly_total_cents"])),
                        str(request["extra_weeks"]),
                        format_money(int(request["extension_charge_cents"])),
                    ],
                    [
                        "Re-resolved current price lists (stated, not substituted)",
                        format_money(int(request["reresolved_weekly_total_cents"])),
                        str(request["extra_weeks"]),
                        format_money(
                            int(request["extra_weeks"])
                            * int(request["reresolved_weekly_total_cents"])
                        ),
                    ],
                ],
            ),
            lines_section(
                "Rechecks",
                [
                    f"Credit check: {'passed' if request['credit_ok'] else 'failed'}",
                    f"Stock check: {'passed' if request['stock_ok'] else 'failed'}",
                    "Rate variance: "
                    + (
                        "not stated (zero snapshotted total)"
                        if variance is None
                        else f"{variance} bp"
                    ),
                ],
            ),
        ],
        totals=[("Extension charge at snapshotted rates", int(request["extension_charge_cents"]))],
        notes=notes_with(
            request["decision_reason"] and f"Decision reason: {request['decision_reason']}",
            request["notes"],
            "An approved request applies exactly once and only from the "
            "current expected end stated above; a moved end makes it stale.",
        ),
    )
