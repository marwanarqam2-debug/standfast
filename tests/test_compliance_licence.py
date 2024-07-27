"""Driver licences project into the compliance calendar."""

from __future__ import annotations

from datetime import date

from standfast.compliance import list_obligations
from standfast.compliance_derived import sync_derived_obligations
from standfast.doctor import doctor_report
from standfast.fleet import record_licence, revoke_licence
from standfast.store import Database
from standfast.workforce import create_crew


def test_licence_derived_obligation_lifecycle(db: Database, actor: str) -> None:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    licence = record_licence(
        db,
        actor=actor,
        member_id=crew["members"][0]["id"],
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    first = sync_derived_obligations(db, actor=actor)
    assert first["created"] == 1
    obligations = list_obligations(db, as_of=date(2026, 12, 25))
    assert len(obligations) == 1
    assert obligations[0]["entity_type"] == "driver_licence"
    assert obligations[0]["due_on"] == "2030-01-01"
    assert "Dee Driver" in obligations[0]["title"]
    second = sync_derived_obligations(db, actor=actor)
    assert second["created"] == 0
    assert second["unchanged"] == 1
    revoke_licence(db, actor=actor, licence_id=licence["id"], reason="left")
    third = sync_derived_obligations(db, actor=actor)
    assert third["retired"] == 1
    report = doctor_report(db)
    assert report["exit_code"] == 0
