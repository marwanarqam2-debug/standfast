"""Investigation report document: evidence, findings, actions."""

from __future__ import annotations

from datetime import date

from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.investigations import get_investigation
from standfast.store import Database, Row


def investigation_document(
    db: Database, investigation_id: int, *, issued_on: date | None = None
) -> Row:
    investigation = get_investigation(db, investigation_id)
    meta = meta_pairs(
        ("Investigation", investigation["reference"]),
        ("Incident", investigation["incident_reference"]),
        ("Severity", investigation["incident_severity"]),
        ("Status", investigation["status"]),
        ("Lead investigator", investigation["lead_investigator"]),
        ("Opened", f"{investigation['opened_on']} by {investigation['opened_by']}"),
        ("Due", investigation["due_on"]),
        ("Root cause category", investigation["root_cause_category"]),
        (
            "Concluded",
            f"{investigation['concluded_on']} by {investigation['concluded_by']}"
            if investigation["root_cause_category"]
            else None,
        ),
        (
            "Signed off",
            f"{investigation['signed_off_on']} by {investigation['signed_off_by']}"
            if investigation["signed_off_by"]
            else None,
        ),
    )
    evidence_rows = [
        [
            str(item["collected_on"]),
            str(item["kind"]),
            str(item["description"]),
            str(item["collected_by"]),
            str(item["reference_path"] or ""),
        ]
        for item in investigation["evidence"]
    ]
    recommendation_rows = [
        [
            str(item["description"]),
            str(item["priority"]),
            str(item["owner"]),
            str(item["due_on"]),
            str(item["status"]),
            str(item["corrective_action_status"] or ""),
        ]
        for item in investigation["recommendations"]
    ]
    sections = [
        table_section(
            "Evidence log",
            ["Collected", "Kind", "Description", "By", "Reference"],
            evidence_rows,
        )
    ]
    if investigation["findings_summary"]:
        sections.append(
            lines_section(
                "Findings",
                [
                    str(investigation["findings_summary"]),
                    f"Root cause: {investigation['root_cause_detail']}",
                ],
            )
        )
    sections.append(
        table_section(
            "Recommendations",
            ["Recommendation", "Priority", "Owner", "Due", "Status", "Action status"],
            recommendation_rows,
        )
    )
    return new_document(
        db,
        kind="investigation",
        title=f"Investigation {investigation['reference']}: {investigation['title']}",
        reference=str(investigation["reference"]),
        party_name=str(investigation["lead_investigator"]),
        issued_on=issued_on,
        meta=meta,
        sections=sections,
        notes=notes_with(
            "Evidence is append-only; sign-off is segregated from the"
            " lead investigator and whoever concluded."
        ),
    )
