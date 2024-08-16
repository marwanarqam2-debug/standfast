from __future__ import annotations
import sys

import json
import stat
from datetime import date
from pathlib import Path

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ValidationError
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.jobs import schedule_job
from standfast.labour_reports import (
    design_variance_report,
    labour_cost_report,
    payroll_export,
)
from standfast.store import Database
from standfast.timesheet_lifecycle import approve_timesheet, submit_timesheet
from standfast.timesheets import add_entry, create_timesheet
from standfast.workforce import add_crew_member, create_crew

MONDAY = date(2026, 12, 21)


def _setup(db: Database) -> tuple[int, int, int]:
    """Member, crew, customer ids; member rate 2400c/h."""
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="=Jo", hourly_rate_cents=2400
    )
    customer = create_customer(db, actor="sam", name="Acme")
    return int(crew["members"][0]["id"]), int(crew["id"]), int(customer["id"])


def _approved_sheet(db: Database, member_id: int) -> int:
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    add_entry(db, actor="sam", timesheet_id=sid, entry_date=MONDAY, minutes=540)
    add_entry(
        db,
        actor="sam",
        timesheet_id=sid,
        entry_date=date(2026, 12, 22),
        minutes=60,
        kind="travel",
    )
    submit_timesheet(db, actor="sam", timesheet_id=sid)
    approve_timesheet(db, actor="pat", timesheet_id=sid)
    return sid


def test_labour_cost_groupings_reconcile(db: Database) -> None:
    member_id, _crew_id, _customer_id = _setup(db)
    _approved_sheet(db, member_id)
    # 480 standard (19200) + 60 overtime (3600) + 60 travel (2400) = 25200.
    for group_by in ("week", "member", "job", "hire", "customer"):
        report = labour_cost_report(db, group_by=group_by)
        assert report["total_minutes"] == 600, group_by
        assert report["total_cost_cents"] == 25200, group_by
    by_job = labour_cost_report(db, group_by="job")
    assert by_job["rows"][0]["label"] == "(unassigned)"
    ranged = labour_cost_report(db, group_by="week", date_from=date(2026, 12, 22))
    assert ranged["total_minutes"] == 60
    with pytest.raises(ValidationError):
        labour_cost_report(db, group_by="nonsense")


def test_draft_and_submitted_do_not_count(db: Database) -> None:
    member_id, _crew_id, _customer_id = _setup(db)
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    add_entry(db, actor="sam", timesheet_id=int(sheet["id"]), entry_date=MONDAY, minutes=480)
    assert labour_cost_report(db)["total_cost_cents"] == 0
    submit_timesheet(db, actor="sam", timesheet_id=int(sheet["id"]))
    assert labour_cost_report(db)["total_cost_cents"] == 0


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_payroll_export_guards_and_writes(db: Database, tmp_path: Path) -> None:
    member_id, _crew_id, _customer_id = _setup(db)
    _approved_sheet(db, member_id)
    result = payroll_export(db, actor="sam", week_start=MONDAY)
    assert result["row_count"] == 1
    assert result["total_cost_cents"] == 25200
    assert "'=Jo" in result["content"]  # formula guard on the name
    assert "standard_minutes" in result["content"].splitlines()[0]
    out = tmp_path / "payroll.csv"
    written = payroll_export(db, actor="sam", week_start=MONDAY, out_path=out)
    assert "content" not in written
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    with pytest.raises(Exception) as caught:
        payroll_export(db, actor="sam", week_start=MONDAY, out_path=out)
    assert getattr(caught.value, "code", "") == "file_exists"
    with pytest.raises(ValidationError):
        payroll_export(db, actor="sam", week_start=date(2026, 12, 22))


def test_design_variance(db: Database) -> None:
    member_id, crew_id, customer_id = _setup(db)
    create_component(
        db,
        actor="sam",
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
    )
    hire = create_hire(
        db,
        actor="sam",
        customer_id=customer_id,
        start_date=MONDAY,
        expected_end_date=date(2027, 1, 4),
    )
    hire_id = int(hire["id"])
    add_line(db, actor="sam", hire_id=hire_id, sku="TUBE-1", quantity=10)
    reserve_hire(db, actor="sam", hire_id=hire_id)
    job = schedule_job(
        db,
        actor="sam",
        kind="erect",
        scheduled_date=MONDAY,
        start_time="08:00",
        end_time="16:00",
        hire_id=hire_id,
        crew_id=crew_id,
    )
    # No design yet: estimate null, actual 0.
    rows = design_variance_report(db, hire_id=hire_id)
    assert rows[0]["estimate_minutes"] is None
    assert rows[0]["variance_minutes"] is None
    # Attach a converted quote carrying a 6.0 crew-hour erection estimate.
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO quotes (reference, customer_id, status, valid_until,"
            " hire_start_date, hire_end_date, hire_weeks, converted_hire_id,"
            " design_json, sent_on, accepted_on, created_by, created_at)"
            " VALUES ('Q-1', ?, 'converted', '2027-01-31', '2026-12-21',"
            " '2027-01-04', 2, ?, ?, '2026-12-20', '2026-12-20', 'sam', '2026-12-21')",
            (customer_id, hire_id, json.dumps({"erection_crew_hours": 6.0})),
        )
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    sid = int(sheet["id"])
    add_entry(
        db,
        actor="sam",
        timesheet_id=sid,
        entry_date=MONDAY,
        minutes=480,
        job_id=int(job["id"]),
    )
    submit_timesheet(db, actor="sam", timesheet_id=sid)
    approve_timesheet(db, actor="pat", timesheet_id=sid)
    rows = design_variance_report(db, hire_id=hire_id)
    assert rows[0]["estimate_minutes"] == 360
    assert rows[0]["actual_minutes"] == 480
    assert rows[0]["variance_minutes"] == 120
    assert rows[0]["variance_bp"] == 3333
    by_customer = labour_cost_report(db, group_by="customer")
    assert by_customer["rows"][0]["label"] == "Acme"


def test_crew_utilisation_actual_minutes(db: Database) -> None:
    from standfast.analytics.utilisation import crew_utilisation

    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2400
    )
    member_id = int(crew["members"][0]["id"])
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    add_entry(db, actor="sam", timesheet_id=int(sheet["id"]), entry_date=MONDAY, minutes=480)
    submit_timesheet(db, actor="sam", timesheet_id=int(sheet["id"]))
    approve_timesheet(db, actor="pat", timesheet_id=int(sheet["id"]))
    result = crew_utilisation(db, date_from=MONDAY, date_to=date(2026, 12, 27))
    crew = result["crews"][0]
    assert crew["actual_minutes"] == 480
    assert crew["booked_minutes"] == 0
    assert crew["actual_vs_booked_basis_points"] is None


def test_hire_labour_margin(db: Database) -> None:
    from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
    from standfast.labour_reports import hire_labour_margin_report

    member_id, crew_id, customer_id = _setup(db)
    create_component(
        db,
        actor="sam",
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
    )
    hire = create_hire(
        db,
        actor="sam",
        customer_id=customer_id,
        start_date=MONDAY,
        expected_end_date=date(2027, 1, 4),
    )
    hire_id = int(hire["id"])
    add_line(db, actor="sam", hire_id=hire_id, sku="TUBE-1", quantity=10)
    reserve_hire(db, actor="sam", hire_id=hire_id)
    job = schedule_job(
        db,
        actor="sam",
        kind="erect",
        scheduled_date=MONDAY,
        start_time="08:00",
        end_time="16:00",
        hire_id=hire_id,
        crew_id=crew_id,
    )
    sheet = create_timesheet(db, actor="sam", member_id=member_id, week_start=MONDAY)
    add_entry(
        db,
        actor="sam",
        timesheet_id=int(sheet["id"]),
        entry_date=MONDAY,
        minutes=480,
        job_id=int(job["id"]),
    )
    submit_timesheet(db, actor="sam", timesheet_id=int(sheet["id"]))
    approve_timesheet(db, actor="pat", timesheet_id=int(sheet["id"]))
    rows = hire_labour_margin_report(db)
    assert len(rows) == 1
    assert rows[0]["labour_cents"] == 19200
    assert rows[0]["revenue_cents"] == 0
    assert rows[0]["labour_share_basis_points"] is None
    invoice = create_invoice(db, actor="sam", customer_id=customer_id, hire_id=hire_id)
    add_invoice_line(
        db,
        actor="sam",
        invoice_id=int(invoice["id"]),
        description="Hire",
        quantity=1,
        unit_price_cents=38400,
    )
    issue_invoice(db, actor="sam", invoice_id=int(invoice["id"]), issued_on=MONDAY)
    rows = hire_labour_margin_report(db)
    assert rows[0]["revenue_cents"] == 38400
    assert rows[0]["margin_cents"] == 19200
    assert rows[0]["labour_share_basis_points"] == 5000
