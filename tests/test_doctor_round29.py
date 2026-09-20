"""Doctor checks for programmes, waivers and load checks (80)."""

from __future__ import annotations

from standfast.doctor import doctor_report
from standfast.store import Database


def test_doctor_round29_checks_present_and_green(db: Database) -> None:
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    names = {check["name"] for check in report["checks"]}
    assert {
        "programme_phase_coherence",
        "programme_dependency_coherence",
        "waiver_coherence",
        "load_check_coherence",
    } <= names
    for check in report["checks"]:
        if check["name"] in names:
            assert check["status"] == "ok"
