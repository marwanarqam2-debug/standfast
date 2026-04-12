"""Round-29 entities export completely, audit_log still excluded."""

from __future__ import annotations

from standfast.data_export import export_json
from standfast.store import Database


def test_round29_entities_export(db: Database, actor: str) -> None:
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 162
    for entity in (
        "programmes",
        "programme_phases",
        "programme_phase_dependencies",
        "waiver_products",
        "hire_waivers",
        "waiver_claims",
        "load_checks",
    ):
        assert entity in envelope["counts"]
    assert "audit_log" not in envelope["counts"]
