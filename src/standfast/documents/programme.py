"""Programme summary document: phases, dependencies, critical path."""

from __future__ import annotations

from datetime import date

from standfast.documents.core import (
    lines_section,
    meta_pairs,
    new_document,
    notes_with,
    table_section,
)
from standfast.programme_schedule import critical_path
from standfast.programmes import get_programme
from standfast.store import Database, Row


def programme_document(db: Database, programme_id: int, *, issued_on: date | None = None) -> Row:
    programme = get_programme(db, programme_id)
    path = critical_path(db, programme_id)
    phase_rows = [
        [
            str(phase["name"]),
            str(phase["site_name"] or "-"),
            str(phase["planned_start_on"]),
            str(phase["planned_end_on"]),
            str(phase["status"]),
            str(phase["hire_reference"] or phase["job_reference"] or "-"),
        ]
        for phase in programme["phases"]
    ]
    names = {int(phase["id"]): str(phase["name"]) for phase in programme["phases"]}
    dependency_rows = [
        [
            names.get(int(dep["phase_id"]), str(dep["phase_id"])),
            names.get(int(dep["depends_on_phase_id"]), str(dep["depends_on_phase_id"])),
            str(dep["lag_days"]),
        ]
        for dep in programme["dependencies"]
    ]
    critical_names = [str(row["name"]) for row in path["phases"] if row["critical"]]
    meta = meta_pairs(
        ("Programme", programme["reference"]),
        ("Customer", programme["customer_name"]),
        ("Status", programme["status"]),
        ("Window", f"{programme['starts_on']} to {programme['target_end_on']}"),
        ("Earliest finish", path["earliest_finish_on"] or "no live phases"),
        (
            "Slack to target (days)",
            path["slack_to_target_days"] if path["slack_to_target_days"] is not None else "-",
        ),
    )
    return new_document(
        db,
        kind="programme",
        title=f"Programme {programme['reference']}: {programme['title']}",
        reference=str(programme["reference"]),
        party_name=str(programme["customer_name"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            lines_section("Programme", [str(programme["title"])]),
            table_section(
                "Phases",
                ["Phase", "Site", "Planned start", "Planned end", "Status", "Linked"],
                phase_rows,
            ),
            table_section(
                "Dependencies",
                ["Phase", "Depends on", "Lag days"],
                dependency_rows,
            ),
            lines_section(
                "Critical path",
                [" -> ".join(critical_names) if critical_names else "No critical phases."],
            ),
        ],
        totals=[],
        notes=notes_with(
            "Dependencies are finish-to-start with lag; critical phases have zero total float."
        ),
    )
