"""Portal pack document: one customer's scheduled summary.

The pack repeats its manifest hash and the record-only rule in
the document itself: a pack found in a customer's inbox should
still say that Standfast generated it for the record and sent
nothing.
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
from standfast.store import Database, Row


def portal_pack_document(
    db: Database,
    *,
    pack: Row,
    customer_name: str,
    period_from: date,
    period_to: date,
    manifest_sha256: str,
    sections: list[Row],
) -> Row:
    document_sections: list[Row] = []
    for section in sections:
        rows = [[str(cell) for cell in row] for row in section["rows"]]
        if rows:
            document_sections.append(
                table_section(str(section["title"]), list(section["columns"]), rows)
            )
        else:
            document_sections.append(
                lines_section(str(section["title"]), ["Nothing to report in this period."])
            )
    return new_document(
        db,
        kind="portal_pack",
        title=f"Customer pack: {pack['name']}",
        reference=str(pack["reference"]),
        party_name=customer_name,
        issued_on=period_to,
        meta=meta_pairs(
            ("Pack", pack["reference"]),
            ("Cadence", pack["cadence"]),
            ("Period", f"{period_from.isoformat()} to {period_to.isoformat()}"),
            ("Manifest SHA-256", manifest_sha256),
        ),
        sections=document_sections,
        notes=notes_with(
            "Generated for the record only; Standfast does not send this pack.",
            "Figures are as recorded at generation; later corrections appear"
            " in the next pack, never by rewriting this one.",
        ),
    )
