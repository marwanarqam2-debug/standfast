"""Doctor compliance checks (59 checks)."""

from __future__ import annotations

from datetime import date

from standfast.compliance import complete_obligation, create_obligation
from standfast.doctor import doctor_report
from standfast.store import Database


def test_doctor_compliance_checks_ok(db: Database, actor: str) -> None:
    created = create_obligation(
        db,
        actor=actor,
        kind="insurance",
        title="Plant cover",
        owner="ops",
        due_on=date(2027, 1, 31),
        recurrence_months=12,
    )
    complete_obligation(db, actor=actor, obligation_id=created["id"])
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    by_name = {check["name"]: check for check in report["checks"]}
    assert by_name["compliance_derived_sources_exist"]["status"] == "ok"
    assert by_name["compliance_recurrence_chain"]["status"] == "ok"
