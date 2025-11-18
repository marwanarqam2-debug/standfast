"""Roster CLI: text, JSON, exit codes."""

from __future__ import annotations

import json

from tests.conftest import CliRunner


def test_roster_cli_flow(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    assert cli("crew", "add", "--name", "Crew A")[0] == 0
    code, _, err = cli("crew", "member-add", "1", "--name", "Jo", "--hourly-rate", "20")
    assert code == 0, err
    code, out, err = cli(
        "roster",
        "pattern-create",
        "--code",
        "DAY",
        "--name",
        "Day",
        "--start-time",
        "07:00",
        "--end-time",
        "17:00",
        "--break-minutes",
        "60",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["working_minutes"] == 540
    code, out, err = cli(
        "roster",
        "period-create",
        "--name",
        "Week 1",
        "--starts-on",
        "2027-01-04",
        "--ends-on",
        "2027-01-10",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["reference"] == "ROS-000001"
    code, out, err = cli(
        "roster",
        "rotation",
        "1",
        "--member-id",
        "1",
        "--pattern-id",
        "1",
        "--starts-on",
        "2027-01-04",
        "--work-days",
        "5",
        "--rest-days",
        "2",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["assignments_created"] == 7
    code, out, err = cli("roster", "validate", "1", as_json=True)
    assert code == 0, err
    assert json.loads(out)["violation_count"] == 0
    # creator cannot publish; a second actor can
    code, _, _ = cli("roster", "publish", "1", "--published-on", "2027-01-03")
    assert code == 1
    code, out, err = cli(
        "roster",
        "publish",
        "1",
        "--published-on",
        "2027-01-03",
        actor="pat",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["status"] == "published"
    code, out, err = cli("roster", "fairness", "1", as_json=True)
    assert code == 0, err
    assert json.loads(out)["total_working_minutes"] == 5 * 540
    code, out, err = cli("report", "roster-conflicts", "1")
    assert code == 0, err
    assert "conflict_count" in out
