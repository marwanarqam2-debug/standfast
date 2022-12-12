from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False):
        args = ["--db", db_path]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def _seed_crew(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("crew", "add", "--name", "Alpha")[0] == 0
    code, out, _ = cli(
        "crew", "member-add", "1", "--name", "Jo", "--hourly-rate", "24.00", as_json=True
    )
    assert code == 0
    assert json.loads(out)["members"][0]["hourly_rate_cents"] == 2400


def test_cli_timesheet_flow(cli) -> None:
    _seed_crew(cli)
    code, out, _ = cli(
        "timesheet",
        "create",
        "--member-id",
        "1",
        "--week-start",
        "2026-12-21",
        as_json=True,
    )
    assert code == 0
    sheet_id = json.loads(out)["id"]
    code, out, _ = cli(
        "timesheet",
        "add-entry",
        str(sheet_id),
        "--date",
        "2026-12-21",
        "--minutes",
        "540",
        as_json=True,
    )
    assert code == 0
    payload = json.loads(out)
    assert payload["minutes_by_kind"] == {"standard": 480, "overtime": 60}
    assert payload["total_cost_cents"] == 22800
    assert cli("timesheet", "submit", str(sheet_id))[0] == 0
    # Same actor cannot approve: conflict exit 1, typed code on stderr.
    code, _out, err = cli("timesheet", "approve", str(sheet_id))
    assert code == 1
    assert "timesheet_segregation" in err
    assert cli("timesheet", "approve", str(sheet_id), actor="pat")[0] == 0
    code, out, _ = cli("timesheet", "payroll", "--week-start", "2026-12-21", as_json=True)
    assert code == 0
    assert json.loads(out)["total_cost_cents"] == 22800
    code, out, _ = cli("report", "labour-cost", "--group-by", "member", as_json=True)
    assert json.loads(out)["rows"][0]["label"] == "Jo"
    assert cli("timesheet", "pay", str(sheet_id), actor="pat")[0] == 0
    # Text mode renders.
    code, out, _ = cli("timesheet", "list")
    assert code == 0 and "Jo" in out


def test_cli_leave_availability_planner_board(cli) -> None:
    _seed_crew(cli)
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    code, out, _ = cli(
        "leave",
        "request",
        "--member-id",
        "1",
        "--kind",
        "holiday",
        "--from",
        "2026-12-23",
        "--to",
        "2026-12-23",
        as_json=True,
    )
    leave_id = json.loads(out)["id"]
    assert cli("leave", "approve", str(leave_id), actor="pat")[0] == 0
    # Scheduling the crew that day is refused.
    code, _out, err = cli(
        "job",
        "schedule",
        "--kind",
        "deliver",
        "--date",
        "2026-12-23",
        "--start",
        "08:00",
        "--end",
        "10:00",
        "--customer-id",
        "1",
        "--crew-id",
        "1",
    )
    assert code == 1
    assert "crew_member_unavailable" in err
    # Planner skips to Thursday and explains Wednesday.
    code, out, _ = cli(
        "planner",
        "slot",
        "--kind",
        "deliver",
        "--duration-minutes",
        "120",
        "--from",
        "2026-12-23",
        "--to",
        "2026-12-24",
        "--crew-id",
        "1",
        as_json=True,
    )
    slot = json.loads(out)
    assert slot["date"] == "2026-12-24"
    assert slot["blocked_days"][0]["blockers"]
    code, out, _ = cli(
        "planner",
        "suggest-crews",
        "--kind",
        "deliver",
        "--date",
        "2026-12-21",
        "--start",
        "08:00",
        "--end",
        "10:00",
        as_json=True,
    )
    assert json.loads(out)["suggested"][0]["crew_name"] == "Alpha"
    code, out, _ = cli("board", "day", "--date", "2026-12-23", as_json=True)
    assert json.loads(out)["counts"]["crew_away"] == 1
    code, out, _ = cli("board", "week", "--week-start", "2026-12-21")
    assert code == 0 and "2026-12-21" in out
    _code, out, _ = cli(
        "availability",
        "calendar",
        "--crew-id",
        "1",
        "--week-start",
        "2026-12-21",
        as_json=True,
    )
    assert json.loads(out)["days"][2]["available_member_count"] == 0


def test_cli_transfer_flow(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("yard", "add", "--name", "North")[0] == 0
    assert cli("yard", "add", "--name", "South")[0] == 0
    assert cli("location", "add", "--yard-id", "1", "--code", "A1")[0] == 0
    assert cli("location", "add", "--yard-id", "2", "--code", "B1")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-1",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "50",
        )[0]
        == 0
    )
    assert (
        cli(
            "component-location",
            "put-away",
            "--sku",
            "TUBE-1",
            "--location-id",
            "1",
            "--quantity",
            "40",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "transfer",
        "create",
        "--from-yard-id",
        "1",
        "--to-yard-id",
        "2",
        "--line",
        "TUBE-1:1:30",
        as_json=True,
    )
    assert code == 0
    order = json.loads(out)
    order_id, line_id = order["id"], order["lines"][0]["id"]
    assert cli("transfer", "dispatch", str(order_id))[0] == 0
    code, out, _ = cli("report", "transfer-ageing", as_json=True)
    assert json.loads(out)[0]["in_transit_units"] == 30
    code, out, _ = cli(
        "transfer",
        "receive",
        str(order_id),
        "--line-id",
        str(line_id),
        "--location-id",
        "2",
        "--quantity",
        "30",
        as_json=True,
    )
    assert json.loads(out)["status"] == "received"
    code, out, _ = cli("report", "yard-summary", as_json=True)
    summary = {row["yard_name"]: row for row in json.loads(out)}
    assert summary["South"]["serviceable_units"] == 30
    # Bad line shorthand is a typed refusal.
    code, _out, err = cli(
        "transfer",
        "create",
        "--from-yard-id",
        "1",
        "--to-yard-id",
        "2",
        "--line",
        "nonsense",
    )
    assert code == 2
    assert "transfer_line_format_invalid" in err


def test_cli_remaining_labour_commands(cli) -> None:
    _seed_crew(cli)
    _code, out, _ = cli(
        "timesheet",
        "create",
        "--member-id",
        "1",
        "--week-start",
        "2026-12-21",
        as_json=True,
    )
    sheet_id = json.loads(out)["id"]
    _code, out, _ = cli(
        "timesheet",
        "add-entry",
        str(sheet_id),
        "--date",
        "2026-12-21",
        "--minutes",
        "60",
        as_json=True,
    )
    entry_id = json.loads(out)["entries"][0]["id"]
    assert cli("timesheet", "remove-entry", str(sheet_id), str(entry_id))[0] == 0
    assert cli("timesheet", "show", str(sheet_id))[0] == 0
    assert cli("timesheet", "list", "--member-id", "1", "--status", "draft")[0] == 0
    # Leave reject/cancel/list and availability add/remove/list.
    _code, out, _ = cli(
        "leave",
        "request",
        "--member-id",
        "1",
        "--kind",
        "sick",
        "--from",
        "2026-12-22",
        "--to",
        "2026-12-22",
        as_json=True,
    )
    leave_id = json.loads(out)["id"]
    assert cli("leave", "reject", str(leave_id), "--reason", "busy", actor="pat")[0] == 0
    _code, out, _ = cli(
        "leave",
        "request",
        "--member-id",
        "1",
        "--kind",
        "holiday",
        "--from",
        "2026-12-28",
        "--to",
        "2026-12-28",
        as_json=True,
    )
    assert cli("leave", "cancel", str(json.loads(out)["id"]), "--reason", "changed")[0] == 0
    assert cli("leave", "list", "--member-id", "1")[0] == 0
    _code, out, _ = cli(
        "availability",
        "add",
        "--member-id",
        "1",
        "--date",
        "2026-12-21",
        "--reason",
        "dentist",
        "--start",
        "13:00",
        "--end",
        "14:00",
        as_json=True,
    )
    exception_id = json.loads(out)["id"]
    assert cli("availability", "list", "--member-id", "1")[0] == 0
    assert cli("availability", "remove", str(exception_id))[0] == 0
    assert cli("report", "design-variance")[0] == 0
    assert cli("crew", "members", "--crew-id", "1")[0] == 0
    assert cli("crew", "member-rate", "1", "--hourly-rate", "25.00")[0] == 0


def test_cli_remaining_transfer_commands(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("yard", "add", "--name", "North")[0] == 0
    assert cli("yard", "add", "--name", "South")[0] == 0
    assert cli("location", "add", "--yard-id", "1", "--code", "A1")[0] == 0
    assert cli("location", "add", "--yard-id", "2", "--code", "B1")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-1",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "50",
        )[0]
        == 0
    )
    assert (
        cli(
            "component-location",
            "put-away",
            "--sku",
            "TUBE-1",
            "--location-id",
            "1",
            "--quantity",
            "40",
        )[0]
        == 0
    )
    _code, out, _ = cli(
        "transfer",
        "create",
        "--from-yard-id",
        "1",
        "--to-yard-id",
        "2",
        "--line",
        "TUBE-1:1:10:serviceable",
        as_json=True,
    )
    order = json.loads(out)
    order_id, line_id = order["id"], order["lines"][0]["id"]
    assert cli("transfer", "show", str(order_id))[0] == 0
    assert cli("transfer", "list", "--status", "draft")[0] == 0
    assert cli("transfer", "dispatch", str(order_id))[0] == 0
    _code, out, _ = cli(
        "transfer",
        "variance",
        str(order_id),
        "--line-id",
        str(line_id),
        "--quantity",
        "2",
        "--reason",
        "lost",
        as_json=True,
    )
    assert json.loads(out)["total_variance"] == 2
    assert (
        cli(
            "transfer",
            "receive",
            str(order_id),
            "--line-id",
            str(line_id),
            "--location-id",
            "2",
            "--quantity",
            "8",
        )[0]
        == 0
    )
    _code, out, _ = cli(
        "transfer",
        "create",
        "--from-yard-id",
        "1",
        "--to-yard-id",
        "2",
        "--line",
        "TUBE-1:1:5",
        as_json=True,
    )
    assert cli("transfer", "cancel", str(json.loads(out)["id"]), "--reason", "no need")[0] == 0
    # Fulfilment report against a draft hire.
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-12-21",
            "--expected-end",
            "2027-01-04",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-1", "--quantity", "45")[0] == 0
    _code, out, _ = cli("report", "fulfilment", "1", as_json=True)
    plan = json.loads(out)
    assert plan["total_shortfall"] == 7  # 30 north + 8 south shelved
