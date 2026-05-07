"""Handover pack: the manifest of everything handed over for a hire.

A handover is not one certificate; it is the contract, the latest
inspection certificate, the RAMS and the delivery notes, and the
receiving party signs for the set. This document is the index of
that set: one row per component document with the SHA-256 of its
rendered text, so a substituted page is detectable, and an honest
"missing" section naming what the pack does not contain -- a pack
with no inspection says so instead of looking complete. Previewing
burns no numbers for the component documents; hashes are of the
preview rendering at the issue date shown.
"""

from __future__ import annotations

import hashlib
from datetime import date

from standfast.documents.builders import _party, hire_contract_document
from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    render_text,
    table_section,
)
from standfast.documents.operations import delivery_note_document, handover_certificate_document
from standfast.hires import get_hire
from standfast.store import Database, Row, fetch_all, fetch_one


def _entry(kind: str, reference: str, title: str, detail: str, text: str) -> Row:
    return {
        "kind": kind,
        "reference": reference,
        "title": title,
        "detail": detail,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def handover_pack_index(db: Database, hire_id: int, *, issued_on: date | None = None) -> Row:
    """Component documents for a hire, hashed, plus what is missing."""
    hire = get_hire(db, hire_id)
    entries: list[Row] = []
    missing: list[str] = []
    contract = hire_contract_document(db, hire_id, issued_on=issued_on)
    entries.append(
        _entry(
            "hire_contract",
            str(contract["reference"]),
            str(contract["title"]),
            f"hire {hire['reference']} {hire['start_date']} to {hire['expected_end_date']}",
            render_text(contract),
        )
    )
    with db.read() as conn:
        inspection = fetch_one(
            conn,
            "SELECT id, inspected_on, result, next_due_date FROM inspections"
            " WHERE hire_id = ? ORDER BY inspected_on DESC, id DESC LIMIT 1",
            (hire_id,),
        )
        rams = fetch_all(
            conn,
            "SELECT id, reference, title, status, assessor, approved_by,"
            " residual_risk_score, review_due_on FROM risk_assessments"
            " WHERE hire_id = ? AND status != 'superseded' ORDER BY id",
            (hire_id,),
        )
        deliveries = fetch_all(
            conn,
            "SELECT id, reference, kind, scheduled_date, status FROM deliveries"
            " WHERE hire_id = ? AND status != 'cancelled'"
            " ORDER BY scheduled_date, id",
            (hire_id,),
        )
    if inspection is None:
        missing.append("inspection certificate (no inspection recorded for this hire)")
    else:
        certificate = handover_certificate_document(
            db, inspection_id=int(inspection["id"]), issued_on=issued_on
        )
        entries.append(
            _entry(
                "handover_certificate",
                str(certificate["reference"]),
                str(certificate["title"]),
                f"inspected {inspection['inspected_on']}, result {inspection['result']},"
                f" next due {inspection['next_due_date']}",
                render_text(certificate),
            )
        )
    if not rams:
        missing.append("RAMS (no risk assessment linked to this hire)")
    for assessment in rams:
        summary = "\n".join(
            [
                f"RAMS {assessment['reference']}: {assessment['title']}",
                f"Status: {assessment['status']}",
                f"Assessor: {assessment['assessor']}",
                f"Approved by: {assessment['approved_by'] or '-'}",
                f"Residual risk score: {assessment['residual_risk_score']}",
                f"Review due: {assessment['review_due_on'] or '-'}",
            ]
        )
        entries.append(
            _entry(
                "risk_assessment",
                str(assessment["reference"]),
                str(assessment["title"]),
                f"{assessment['status']}, residual risk {assessment['residual_risk_score']}/25",
                summary + "\n",
            )
        )
    if not deliveries:
        missing.append("delivery notes (no delivery recorded for this hire)")
    for delivery in deliveries:
        note = delivery_note_document(db, int(delivery["id"]), issued_on=issued_on)
        entries.append(
            _entry(
                "delivery_note",
                str(note["reference"]),
                str(note["title"]),
                f"{delivery['kind']} {delivery['scheduled_date']}, {delivery['status']}",
                render_text(note),
            )
        )
    return {
        "hire_id": hire_id,
        "hire_reference": hire["reference"],
        "customer_id": hire["customer_id"],
        "entries": entries,
        "missing": missing,
        "complete": not missing,
    }


def handover_pack_document(db: Database, hire_id: int, *, issued_on: date | None = None) -> Row:
    """The pack manifest as a numbered document."""
    index = handover_pack_index(db, hire_id, issued_on=issued_on)
    name, lines = _party(db, int(index["customer_id"]))
    sections: list[Row] = [
        table_section(
            "Pack contents",
            ["Document", "Reference", "Detail", "SHA-256"],
            [
                [str(e["title"]), str(e["reference"]), str(e["detail"]), str(e["sha256"])]
                for e in index["entries"]
            ],
        )
    ]
    if index["missing"]:
        sections.append(
            lines_section(
                "Missing from this pack",
                [f"- {item}" for item in index["missing"]],
            )
        )
    else:
        sections.append(lines_section("Missing from this pack", ["Nothing missing."]))
    return new_document(
        db,
        kind="handover_pack",
        title="Handover Pack Manifest",
        reference=f"hire-{index['hire_reference']}-pack",
        party_name=name,
        party_lines=lines,
        issued_on=issued_on,
        meta=meta_pairs(
            ("Hire", index["hire_reference"]),
            ("Documents", len(index["entries"])),
            ("Complete", "yes" if index["complete"] else "no"),
        ),
        sections=sections,
        notes=notes_with(
            "Each SHA-256 is over the component document's rendered text "
            "at the issue date shown; a page whose hash differs is not "
            "the page listed here.",
            "Signed (handing over): ______________________    "
            "Signed (receiving party): ______________________",
        ),
    )


__all__ = ["handover_pack_document", "handover_pack_index"]
