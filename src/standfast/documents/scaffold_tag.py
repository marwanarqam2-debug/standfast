"""Scaffold tag document: the card itself, printable.

The document repeats the colour, the reasons behind it and the
assessment history, so a card found on a scaffold can be checked
against the record. A red card says do-not-use in the document,
not just in the database.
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
from standfast.scaffold_tags import get_tag
from standfast.store import Database, Row

_KIND_WORDS = {
    "green": "GREEN -- safe to use",
    "amber": "AMBER -- use with caution",
    "red": "RED -- DO NOT USE",
}


def scaffold_tag_document(db: Database, tag_id: int, *, issued_on: date | None = None) -> Row:
    tag = get_tag(db, tag_id)
    kind = str(tag["current_kind"])
    history_rows = [
        [str(row["assessed_on"]), str(row["kind"]), str(row["reason"]), str(row["assessed_by"])]
        for row in tag["history"]
    ]
    notes = notes_with(
        "DO NOT USE this scaffold until a reassessment clears the red tag."
        if kind == "red"
        else None,
        "The colour is derived from the inspection record; it changes only"
        " through a reassessment, never by editing this card.",
    )
    return new_document(
        db,
        kind="scaffold_tag",
        title=f"Scaffold tag: {tag['label']}",
        reference=str(tag["reference"]),
        party_name=str(tag["customer_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Tag", tag["reference"]),
            ("Colour", _KIND_WORDS[kind]),
            ("Hire", tag["hire_reference"]),
            ("Site", tag["site_name"] or "-"),
            ("Status", tag["status"]),
            ("Issued", f"{tag['issued_on']} by {tag['issued_by']}"),
        ),
        sections=[
            lines_section("Why this colour", [str(tag["current_reason"])]),
            table_section(
                "Assessment history",
                ["Assessed", "Colour", "Reason", "By"],
                history_rows,
            ),
        ],
        notes=notes,
    )
