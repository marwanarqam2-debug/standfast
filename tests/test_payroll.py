"""Pay run creation from approved timesheets, exact nets."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.deductions import add_deduction_rule
from standfast.errors import ConflictError
from standfast.payroll import create_pay_run, get_pay_run, list_pay_runs
from standfast.store import Database
from standfast.timesheet_lifecycle import approve_timesheet, submit_timesheet
from standfast.timesheets import add_entry, create_timesheet
from standfast.workforce import add_crew_member, create_crew

MONDAY = date(2026, 1, 5)


def approved_sheet(db: Database, *, name: str = "Jo", minutes: int = 480) -> int:
    crew = create_crew(db, actor="sam", name=f"Crew {name}")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name=name, hourly_rate_cents=2400
    )
    member_id = int(crew["members"][0]["id"])
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    add_entry(db, actor="sam", timesheet_id=int(sheet["id"]), entry_date=MONDAY, minutes=minutes)
    submit_timesheet(db, actor="sam", timesheet_id=int(sheet["id"]))
    approve_timesheet(db, actor="jo", timesheet_id=int(sheet["id"]))
    return member_id


def test_create_pay_run_exact_net(db: Database) -> None:
    approved_sheet(db)
    add_deduction_rule(
        db,
        actor="sam",
        code="PENSION",
        name="Pension (configured)",
        kind="bp",
        rate_bp=500,
    )
    add_deduction_rule(
        db, actor="sam", code="UNION", name="Union dues", kind="flat", flat_cents=250
    )
    run = create_pay_run(
        db,
        actor="sam",
        period_start=MONDAY,
        period_end=date(2026, 1, 11),
        pay_date=date(2026, 1, 15),
    )
    assert run["reference"].startswith("PAY-")
    assert run["gross_cents"] == 8 * 2400
    assert run["deductions_cents"] == 960 + 250
    assert run["net_cents"] == 19_200 - 1_210
    line = run["lines"][0]
    assert line["minutes"] == 480
    assert {d["code"]: d["amount_cents"] for d in line["deductions"]} == {
        "PENSION": 960,
        "UNION": 250,
    }
    assert get_pay_run(db, int(run["id"]))["status"] == "draft"
    assert len(list_pay_runs(db, status="draft")) == 1
    # Same sheets cannot enter a second run.
    with pytest.raises(ConflictError):
        create_pay_run(
            db,
            actor="sam",
            period_start=MONDAY,
            period_end=date(2026, 1, 11),
            pay_date=date(2026, 1, 15),
        )


def test_create_pay_run_no_sheets_refused(db: Database) -> None:
    with pytest.raises(ConflictError) as exc:
        create_pay_run(
            db,
            actor="sam",
            period_start=MONDAY,
            period_end=date(2026, 1, 11),
            pay_date=date(2026, 1, 15),
        )
    assert exc.value.code == "pay_run_no_timesheets"


def test_deductions_exceeding_gross_refused(db: Database) -> None:
    approved_sheet(db, minutes=60)
    add_deduction_rule(db, actor="sam", code="HUGE", name="Huge", kind="flat", flat_cents=999_999)
    with pytest.raises(ConflictError) as exc:
        create_pay_run(
            db,
            actor="sam",
            period_start=MONDAY,
            period_end=date(2026, 1, 11),
            pay_date=date(2026, 1, 15),
        )
    assert exc.value.code == "pay_run_deductions_exceed_gross"
    assert list_pay_runs(db) == []
