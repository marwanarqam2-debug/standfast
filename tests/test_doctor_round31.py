"""Doctor checks for approvals, data quality and rostering (84)."""

from __future__ import annotations

from standfast.doctor import doctor_report
from standfast.store import Database


def test_round31_checks_present_and_clean(db: Database) -> None:
    report = doctor_report(db)
    assert len(report["checks"]) == 84
    names = {check["name"] for check in report["checks"]}
    assert {
        "approval_chain_coherence",
        "approval_delegation_overlap",
        "data_quality_run_counts",
        "roster_coherence",
    } <= names
    assert all(c["status"] == "ok" for c in report["checks"])
