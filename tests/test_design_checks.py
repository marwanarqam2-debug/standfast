"""Independent design checks: segregation, findings, verdicts."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.design_checks import (
    add_design_finding,
    cancel_design_check,
    decide_design_check,
    design_check_summary,
    get_design_check,
    list_design_checks,
    open_design_check,
    resolve_design_finding,
)
from standfast.designs import finalise_design, revise_design, save_design
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.store import Database

BIRDCAGE = {"length_m": "6", "width_m": "4", "height_m": "6"}


@pytest.fixture
def design(db: Database, actor: str) -> dict:
    return save_design(db, actor=actor, name="Atrium", kind="birdcage", spec=BIRDCAGE)


def test_checker_must_be_independent(db: Database, actor: str, design: dict) -> None:
    with pytest.raises(ValidationError):
        open_design_check(db, actor=actor, design_id=int(design["id"]), checker="SAM")
    check = open_design_check(db, actor=actor, design_id=int(design["id"]), checker="bea")
    assert check["reference"].startswith("DCHK-")
    assert check["designer"] == actor
    assert check["open_findings"] == 0
    with pytest.raises(ConflictError):
        open_design_check(db, actor=actor, design_id=int(design["id"]), checker="cid")
    assert [row["id"] for row in list_design_checks(db, checker="bea")] == [check["id"]]


def test_superseded_design_refused(db: Database, actor: str, design: dict) -> None:
    revise_design(db, actor=actor, design_id=int(design["id"]), spec=BIRDCAGE)
    with pytest.raises(StateError):
        open_design_check(db, actor=actor, design_id=int(design["id"]), checker="bea")


def test_findings_and_derived_verdict(db: Database, actor: str, design: dict) -> None:
    check = open_design_check(db, actor=actor, design_id=int(design["id"]), checker="bea")
    with pytest.raises(ValidationError):
        add_design_finding(
            db,
            actor=actor,
            check_id=int(check["id"]),
            severity="major",
            category="ties",
            description="tie spacing unstated",
        )
    major = add_design_finding(
        db,
        actor="bea",
        check_id=int(check["id"]),
        severity="major",
        category="ties",
        description="tie spacing unstated on the east elevation",
    )
    minor = add_design_finding(
        db,
        actor="bea",
        check_id=int(check["id"]),
        severity="minor",
        category="documentation",
        description="drawing revision not cited",
    )
    with pytest.raises(StateError):
        decide_design_check(db, actor="bea", check_id=int(check["id"]), summary="ok")
    with pytest.raises(ValidationError):
        resolve_design_finding(
            db, actor="bea", finding_id=int(major["id"]), resolution="fixed it myself"
        )
    resolve_design_finding(
        db,
        actor=actor,
        finding_id=int(major["id"]),
        resolution="tie spacing added to spec notes",
    )
    decided = decide_design_check(
        db, actor="bea", check_id=int(check["id"]), summary="sound, one comment stands"
    )
    assert decided["status"] == "signed_off"
    assert decided["verdict"] == "pass_with_comments"
    assert decided["open_findings"] == 1
    assert get_design_check(db, int(check["id"]))["findings"][0]["id"] == major["id"]
    assert minor["severity"] == "minor"


def test_critical_finding_fails_and_cannot_be_accepted(
    db: Database, actor: str, design: dict
) -> None:
    check = open_design_check(db, actor=actor, design_id=int(design["id"]), checker="bea")
    critical = add_design_finding(
        db,
        actor="bea",
        check_id=int(check["id"]),
        severity="critical",
        category="loads",
        description="leg load exceeds stated bearing",
    )
    with pytest.raises(ValidationError):
        resolve_design_finding(
            db,
            actor="bea",
            finding_id=int(critical["id"]),
            resolution="accept the risk",
            accept=True,
        )
    decided = decide_design_check(
        db, actor="bea", check_id=int(check["id"]), summary="not safe to build"
    )
    assert decided["status"] == "rejected"
    assert decided["verdict"] == "fail"
    assert decided["open_critical"] == 1


def test_clean_pass_and_cancel(db: Database, actor: str, design: dict) -> None:
    check = open_design_check(db, actor=actor, design_id=int(design["id"]), checker="bea")
    with pytest.raises(ValidationError):
        decide_design_check(db, actor=actor, check_id=int(check["id"]), summary="fine")
    decided = decide_design_check(db, actor="bea", check_id=int(check["id"]), summary="checked")
    assert decided["verdict"] == "pass"
    other = save_design(db, actor=actor, name="Yard", kind="birdcage", spec=BIRDCAGE)
    second = open_design_check(db, actor=actor, design_id=int(other["id"]), checker="bea")
    cancelled = cancel_design_check(
        db, actor=actor, check_id=int(second["id"]), reason="design withdrawn"
    )
    assert cancelled["status"] == "cancelled"


def test_summary_counts_unchecked_final(db: Database, actor: str, design: dict) -> None:
    finalise_design(db, actor=actor, design_id=int(design["id"]))
    summary = design_check_summary(db, as_of=date(2026, 12, 27))
    assert summary["final_designs_without_signoff"] == 1
    check = open_design_check(
        db,
        actor=actor,
        design_id=int(design["id"]),
        checker="bea",
        requested_on=date(2026, 12, 1),
    )
    add_design_finding(
        db,
        actor="bea",
        check_id=int(check["id"]),
        severity="critical",
        category="geometry",
        description="bay width inconsistent",
    )
    summary = design_check_summary(db, as_of=date(2026, 12, 27))
    assert summary["checks"]["open"] == 1
    assert summary["open_critical_findings"] == 1
    assert summary["open_over_14_days"] == 1
    decide_design_check(db, actor="bea", check_id=int(check["id"]), summary="fail", fail=True)
    assert design_check_summary(db)["checks"]["rejected"] == 1
