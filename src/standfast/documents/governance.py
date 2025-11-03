"""Governance documents: approval chains, data-quality runs, rosters."""

from __future__ import annotations

from datetime import date

from standfast.approvals import get_chain
from standfast.documents.core import new_document, table_section
from standfast.money import format_money
from standfast.store import Database, Row


def approval_document(db: Database, chain_id: int, *, issued_on: date | None = None) -> Row:
    chain = get_chain(db, chain_id)
    meta = [
        ("Chain", str(chain["reference"])),
        ("Subject", f"{chain['subject_kind']} {chain['subject_reference']}"),
        ("Status", str(chain["status"])),
        ("Requested", f"{chain['requested_on']} by {chain['requested_by']}"),
        ("Expires", str(chain["expires_on"])),
    ]
    if chain["amount_cents"] is not None:
        meta.append(("Amount", format_money(int(chain["amount_cents"]))))
    if chain["amount_bp"] is not None:
        meta.append(("Amount (basis points)", str(chain["amount_bp"])))
    if chain["applied_by"]:
        meta.append(("Applied", f"{chain['applied_on']} by {chain['applied_by']}"))
    step_rows = [
        [
            str(step["step_number"]),
            str(step["required_role"] or step["named_approver"]),
            str(step["status"]),
            str(step["decided_by"] or ""),
            str(step["decided_on"] or ""),
            str(step["delegated_from"] or ""),
            str(step["decision_notes"] or ""),
        ]
        for step in chain["steps"]
    ]
    return new_document(
        db,
        kind="approval",
        title=f"Approval {chain['reference']}: {chain['title']}",
        reference=str(chain["reference"]),
        party_name=str(chain["requested_by"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Steps",
                ["Step", "Approver", "Status", "Decided by", "On", "Delegated from", "Notes"],
                step_rows,
            )
        ],
        notes=[
            "Steps are decided strictly in order; the requester never"
            " decides and no actor decides two steps."
        ],
    )
