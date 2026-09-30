"""Independent design-check sign-off document.

Prints the check as decided: designer and checker named
separately (they are never the same person), the verdict derived
from the findings at decision time, and every finding with its
state. An open or cancelled check prints that state plainly --
the document never presents an undecided check as signed off.
"""

from __future__ import annotations

from datetime import date

from standfast.design_checks import get_design_check
from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.store import Database, Row


def design_check_document(db: Database, check_id: int, *, issued_on: date | None = None) -> Row:
    """One independent design check with its findings and verdict."""
    check = get_design_check(db, check_id)
    state_lines = [
        f"Status: {check['status']}",
        f"Designer: {check['designer']}",
        f"Checker: {check['checker']} (independent of the designer)",
    ]
    if check["status"] == "signed_off":
        state_lines.append(
            f"Signed off with verdict {check['verdict']} on"
            f" {check['decided_on']}: {check['summary']}"
        )
    elif check["status"] == "rejected":
        state_lines.append(f"Rejected on {check['decided_on']}: {check['summary']}")
    elif check["status"] == "cancelled":
        state_lines.append(f"Cancelled: {check['cancel_reason']}")
    else:
        state_lines.append(
            "This check is still open; it is not a sign-off and the"
            " design must not be relied on as independently checked."
        )
    finding_rows = [
        [
            str(finding["severity"]),
            str(finding["category"]),
            str(finding["description"]),
            str(finding["status"]),
            str(finding["resolution"] or ""),
        ]
        for finding in check["findings"]
    ]
    sections: list[Row] = [lines_section("Check state", state_lines)]
    if finding_rows:
        sections.append(
            table_section(
                "Findings",
                ["Severity", "Category", "Finding", "State", "Resolution"],
                finding_rows,
            )
        )
    else:
        sections.append(lines_section("Findings", ["No findings were raised."]))
    return new_document(
        db,
        kind="design_check_signoff",
        title=f"Design check {check['reference']}",
        reference=str(check["reference"]),
        party_name=str(check["design_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Check", check["reference"]),
            ("Design", check["design_reference"]),
            ("Design name", check["design_name"]),
            ("Design kind", check["design_kind"]),
            ("Design revision", check["design_revision"]),
            ("Designer", check["designer"]),
            ("Checker", check["checker"]),
            ("Requested by", check["requested_by"]),
            ("Requested on", check["requested_on"]),
            ("Verdict", check["verdict"]),
            ("Decided on", check["decided_on"]),
        ),
        sections=sections,
        notes=notes_with(
            check["notes"],
            "The verdict was derived from the findings open at decision"
            " time; later findings belong to a new check, not this record.",
        ),
    )
