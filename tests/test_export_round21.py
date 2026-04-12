"""Export includes compliance obligations (127 entities)."""

from __future__ import annotations

from datetime import date

from standfast.compliance import create_obligation
from standfast.data_export import export_json
from standfast.store import Database


def test_export_compliance_obligations(db: Database, actor: str) -> None:
    create_obligation(
        db,
        actor=actor,
        kind="insurance",
        title="Plant cover",
        owner="ops",
        due_on=date(2027, 1, 1),
    )
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 162
    rows = envelope["entities"]["compliance_obligations"]
    assert rows[0]["title"] == "Plant cover"
    assert rows[0]["source_type"] == "manual"
