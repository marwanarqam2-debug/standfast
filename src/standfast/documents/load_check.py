"""Load check report document: inputs, figures, verdict, disclaimer.

The document renders the snapshotted record exactly -- it never
recomputes -- and carries the estimating-aid disclaimer and the
stated assumptions on its face, so a printed copy cannot be
mistaken for structural certification.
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
from standfast.load_checks import get_load_check
from standfast.store import Database, Row


def _verdict(passed: object) -> str:
    return "PASS" if passed else "FAIL"


def load_check_document(db: Database, load_check_id: int, *, issued_on: date | None = None) -> Row:
    check = get_load_check(db, load_check_id)
    meta = meta_pairs(
        ("Load check", check["reference"]),
        ("Checked", f"{check['checked_on']} by {check['checked_by']}"),
        ("Overall", _verdict(check["overall_pass"])),
        ("Bearing", _verdict(check["bearing_pass"])),
        ("Ties / wind", _verdict(check["tie_pass"])),
        (
            "Design",
            f"{check['design_reference']} {check['design_name'] or ''}".strip()
            if check["design_reference"]
            else None,
        ),
    )
    input_rows = [
        ["Total load (kg)", str(check["total_load_kg"])],
        ["Legs", str(check["leg_count"])],
        ["Ground bearing (kPa)", str(check["ground_bearing_kpa"])],
        [
            "Proposed spreader side (mm)",
            str(check["proposed_spreader_side_mm"] or "sized by check"),
        ],
        ["Tie duty class", str(check["tie_duty_class"])],
        ["Ties provided", str(check["tie_count"])],
        ["Facade area (m2)", str(check["facade_area_m2"])],
        ["Wind speed (m/s)", str(check["wind_speed_ms"])],
        ["Solidity (bp)", str(check["solidity_bp"])],
    ]
    result_rows = [
        ["Leg load (kg)", str(check["leg_load_kg"])],
        ["Leg load (kN)", str(check["leg_load_kn"])],
        ["Required spreader area (m2)", str(check["required_spreader_area_m2"])],
        ["Required spreader side (mm)", str(check["required_spreader_side_mm"])],
        ["Bearing pressure (kPa)", str(check["bearing_pressure_kpa"])],
        ["Bearing utilisation (bp)", str(check["utilisation_bp"])],
        ["Wind pressure (Pa)", str(check["wind_pressure_pa"])],
        ["Wind force (kN)", str(check["wind_force_kn"])],
        ["Tie allowable (kN each)", str(check["tie_allowable_kn"])],
        ["Ties required", str(check["required_ties"])],
    ]
    notes = notes_with(
        f"Assumptions: {check['assumptions']}.",
        check["disclaimer"],
        check["notes"],
    )
    return new_document(
        db,
        kind="load_check",
        title=f"Load check {check['reference']}: {check['title']}",
        reference=str(check["reference"]),
        party_name="Design file",
        issued_on=issued_on,
        meta=meta,
        sections=[
            lines_section("Check", [str(check["title"])]),
            table_section("Inputs", ["Item", "Value"], input_rows),
            table_section("Results", ["Item", "Value"], result_rows),
        ],
        totals=[],
        notes=notes,
    )
