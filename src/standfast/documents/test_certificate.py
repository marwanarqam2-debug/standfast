"""Test certificate document: one batch test, stated exactly.

The certificate shows what was tested, by what method, how many
passed and failed, and where the failures went (quarantine) or the
passes returned from. It certifies the record, not the component:
units not in the batch are not covered, and the document says so.
"""

from __future__ import annotations

from datetime import date

from standfast.documents.core import lines_section, new_document, table_section
from standfast.money import basis_points
from standfast.store import Database, Row
from standfast.testing import get_test


def test_certificate_document(db: Database, test_id: int, *, issued_on: date | None = None) -> Row:
    record = get_test(db, test_id)
    tested = int(record["quantity_tested"])
    passed = int(record["quantity_passed"])
    failed = int(record["quantity_failed"])
    if record["source_pool"] == "quarantine":
        movement = (
            f"{passed} passed unit(s) returned from quarantine to serviceable stock; "
            f"{failed} failed unit(s) remain quarantined."
        )
    else:
        movement = (
            f"{passed} passed unit(s) remain in serviceable stock; "
            f"{failed} failed unit(s) moved to quarantine."
        )
    sections: list[Row] = [
        table_section(
            "Batch result",
            ["Item", "Quantity"],
            [
                ["Units tested", str(tested)],
                ["Units passed", str(passed)],
                ["Units failed", str(failed)],
                ["Pass rate (basis points)", str(basis_points(passed, tested))],
            ],
        ),
        lines_section("Stock movement", [movement]),
        lines_section(
            "Scope",
            [
                "This certificate covers only the units in this batch, tested "
                f"on {record['tested_on']} by {record['tester']}. Units not in "
                "the batch are not certified by this document."
            ],
        ),
    ]
    if record["notes"]:
        sections.append(lines_section("Notes", [str(record["notes"])]))
    return new_document(
        db,
        kind="test_certificate",
        title="Component test certificate",
        reference=str(record["reference"]),
        party_name=f"{record['sku']} — {record['component_name']}",
        issued_on=issued_on,
        meta=[
            ("Component", f"{record['sku']} ({record['category']})"),
            ("Test kind", str(record["kind"])),
            ("Method", str(record["method"])),
            ("Regime", str(record["regime_code"] or "ad hoc")),
            ("Tested on", str(record["tested_on"])),
            ("Tester", str(record["tester"])),
            ("Source pool", str(record["source_pool"])),
        ],
        sections=sections,
    )
