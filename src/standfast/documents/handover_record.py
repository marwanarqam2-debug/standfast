"""Handover certificate record document.

Prints the signed certificate as recorded: both signatories and
roles, the tag colour and inspection result snapshotted at
issue, and the expiry tied to the inspection cycle. A revoked
or expired certificate prints that state plainly -- the document
never presents a withdrawn handover as live.
"""

from __future__ import annotations

from datetime import date

from standfast.documents.core import lines_section, meta_pairs, new_document, notes_with
from standfast.handover import get_handover
from standfast.store import Database, Row


def handover_record_document(
    db: Database, certificate_id: int, *, issued_on: date | None = None
) -> Row:
    """One handover certificate as signed, with its derived state."""
    certificate = get_handover(db, certificate_id, as_of=issued_on)
    state_lines = [
        f"Status: {certificate['derived_status']}",
        f"Tag colour at issue: {certificate['tag_kind'] or 'not issued'}",
        f"Inspection result at issue: {certificate['inspection_result'] or 'not issued'}",
    ]
    if certificate["derived_status"] == "expired":
        state_lines.append(
            f"This certificate expired on {certificate['expires_on']} with the"
            " inspection cycle; re-inspect and re-issue before relying on it."
        )
    if certificate["derived_status"] == "revoked":
        state_lines.append(
            f"Revoked on {certificate['revoked_on']} by {certificate['revoked_by']}:"
            f" {certificate['revoke_reason']}"
        )
    return new_document(
        db,
        kind="handover_record",
        title=f"Handover certificate {certificate['reference']}",
        reference=str(certificate["reference"]),
        party_name=str(certificate["customer_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Certificate", certificate["reference"]),
            ("Hire", certificate["hire_reference"]),
            ("Customer", certificate["customer_name"]),
            ("Tag", certificate["tag_reference"]),
            ("Issued on", certificate["issued_on"]),
            ("Accepted on", certificate["accepted_on"]),
            ("Expires on", certificate["expires_on"]),
            (
                "Issuer",
                certificate["issuer_name"]
                and f"{certificate['issuer_name']} ({certificate['issuer_role']})",
            ),
            (
                "Receiver",
                certificate["receiver_name"]
                and f"{certificate['receiver_name']} ({certificate['receiver_role']})",
            ),
        ),
        sections=[lines_section("State at issue", state_lines)],
        notes=notes_with(
            certificate["notes"],
            "The tag colour and inspection result are the snapshot taken at"
            " issue; later reassessment does not rewrite this record.",
        ),
    )
