"""Payroll CLI end to end: deductions, run, approve, pay, payslip."""

from __future__ import annotations

import json


def test_payroll_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("crew", "add", "--name", "Alpha")[0] == 0
    assert cli("crew", "member-add", "1", "--name", "Jo", "--hourly-rate", "24.00")[0] == 0
    code, out, _ = cli(
        "timesheet",
        "create",
        "--member-id",
        "1",
        "--week-start",
        "2026-01-05",
        as_json=True,
    )
    sheet_id = json.loads(out)["id"]
    assert (
        cli(
            "timesheet",
            "add-entry",
            str(sheet_id),
            "--date",
            "2026-01-05",
            "--minutes",
            "480",
        )[0]
        == 0
    )
    assert cli("timesheet", "submit", str(sheet_id))[0] == 0
    assert cli("timesheet", "approve", str(sheet_id), actor="pat")[0] == 0
    code, out, _ = cli(
        "payroll",
        "deductions-add",
        "--code",
        "PENSION",
        "--name",
        "Pension",
        "--kind",
        "bp",
        "--rate-bp",
        "500",
        as_json=True,
    )
    assert code == 0
    code, out, _ = cli(
        "payroll",
        "create",
        "--period-start",
        "2026-01-05",
        "--period-end",
        "2026-01-11",
        "--pay-date",
        "2026-01-15",
        as_json=True,
    )
    assert code == 0
    run = json.loads(out)
    assert run["net_cents"] == 19_200 - 960
    line_id = run["lines"][0]["id"]
    # Creator cannot approve.
    code, _, err = cli("payroll", "approve", str(run["id"]))
    assert code == 1 and "pay_run_approve_segregation" in err
    assert cli("payroll", "approve", str(run["id"]), actor="pat")[0] == 0
    assert cli("payroll", "pay", str(run["id"]), "--reference", "BACS-1", actor="pat")[0] == 0
    code, out, _ = cli("document", "payslip", str(line_id))
    assert code == 0 and "Payslip" in out and "Jo" in out
    code, out, _ = cli("report", "payroll-ytd", "--year", "2026", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["net_cents"] == 18_240
    code, out, _ = cli("payroll", "list")
    assert code == 0 and "PAY-" in out
