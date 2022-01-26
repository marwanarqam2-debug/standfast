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


def seed_on_hire(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-48-3M",
            "--name",
            "Steel tube 3.0 m",
            "--category",
            "tube",
            "--stock",
            "500",
        )[0]
        == 0
    )
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-01-05",
            "--expected-end",
            "2026-02-02",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-48-3M", "--quantity", "10")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("hire", "dispatch", "1")[0] == 0


def test_crew_vehicle_job_flow_json(cli) -> None:
    seed_on_hire(cli)
    code, out, _ = cli(
        "crew",
        "add",
        "--name",
        "Alpha",
        "--member",
        "Jo Mercer:supervisor",
        "--member",
        "Pat Doyle:scaffolder",
        as_json=True,
    )
    assert code == 0
    crew = json.loads(out)
    assert crew["member_count"] == 2
    assert {m["role"] for m in crew["members"]} == {"supervisor", "scaffolder"}

    code, out, _ = cli(
        "vehicle",
        "add",
        "--registration",
        "sf24 abc",
        "--kind",
        "flatbed",
        "--capacity-kg",
        "3500",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["registration"] == "SF24 ABC"

    code, out, _ = cli(
        "job",
        "schedule",
        "--kind",
        "inspect",
        "--date",
        "2026-01-12",
        "--start",
        "09:00",
        "--end",
        "10:00",
        "--hire-id",
        "1",
        "--crew-id",
        "1",
        "--vehicle-id",
        "1",
        as_json=True,
    )
    assert code == 0
    job = json.loads(out)
    assert job["reference"] == "JOB-000001"
    assert job["crew_name"] == "Alpha"
    assert job["vehicle_registration"] == "SF24 ABC"

    # Same crew, overlapping time: conflict, exit 1, stable code.
    code, _, err = cli(
        "job",
        "schedule",
        "--kind",
        "deliver",
        "--date",
        "2026-01-12",
        "--start",
        "09:30",
        "--end",
        "10:30",
        "--hire-id",
        "1",
        "--crew-id",
        "1",
        as_json=True,
    )
    assert code == 1
    assert json.loads(err)["error"]["code"] == "crew_conflict"

    assert cli("job", "start", "1")[0] == 0
    code, out, _ = cli(
        "job",
        "complete",
        "1",
        "--inspection-result",
        "advisory",
        "--defect",
        "minor:Ladder gate stiff",
        "--inspected-on",
        "2026-01-12",
        as_json=True,
    )
    assert code == 0
    completed = json.loads(out)
    assert completed["status"] == "completed"
    assert completed["inspection"]["next_due_date"] == "2026-01-19"
    assert completed["inspection"]["defects"][0]["severity"] == "minor"


def test_inspection_commands_and_due_report(cli) -> None:
    seed_on_hire(cli)
    code, out, _ = cli("inspection", "due", "--as-of", "2026-01-09", as_json=True)
    assert code == 0
    due = json.loads(out)
    assert due[0]["never_inspected"] is True
    assert due[0]["days_overdue"] == 4

    code, out, _ = cli(
        "inspection",
        "record",
        "--hire-id",
        "1",
        "--date",
        "2026-01-09",
        "--result",
        "fail",
        "--defect",
        "critical:Missing ties on lift 3",
        "--next-due",
        "2026-01-11",
        "--override-reason",
        "re-inspect after ties fitted",
        as_json=True,
    )
    assert code == 0
    inspection = json.loads(out)
    assert inspection["next_due_date"] == "2026-01-11"
    assert inspection["open_defect_count"] == 1

    code, out, _ = cli("inspection", "list", "--hire-id", "1", as_json=True)
    assert code == 0
    assert [i["result"] for i in json.loads(out)] == ["fail"]

    # Fail without a defect is a validation error, exit 2.
    code, _, err = cli(
        "inspection",
        "record",
        "--hire-id",
        "1",
        "--date",
        "2026-01-11",
        "--result",
        "fail",
        as_json=True,
    )
    assert code == 2
    assert json.loads(err)["error"]["code"] == "inspection_fail_no_defects"


def test_job_list_reschedule_cancel_and_overdue_report(cli) -> None:
    seed_on_hire(cli)
    assert (
        cli(
            "job",
            "schedule",
            "--kind",
            "collect",
            "--date",
            "2026-01-20",
            "--start",
            "08:00",
            "--end",
            "09:00",
            "--hire-id",
            "1",
        )[0]
        == 0
    )
    code, out, _ = cli("report", "jobs-overdue", "--as-of", "2026-01-23", as_json=True)
    assert code == 0
    overdue = json.loads(out)
    assert [(j["kind"], j["days_overdue"]) for j in overdue] == [("collect", 3)]

    code, out, _ = cli(
        "job",
        "reschedule",
        "1",
        "--date",
        "2026-01-24",
        "--start",
        "08:00",
        "--end",
        "09:00",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["scheduled_date"] == "2026-01-24"

    code, out, _ = cli("job", "list", "--status", "scheduled")
    assert code == 0
    assert "JOB-000001" in out

    assert cli("job", "cancel", "1", "--reason", "customer delayed")[0] == 0
    code, out, _ = cli("job", "show", "1", as_json=True)
    assert json.loads(out)["cancel_reason"] == "customer delayed"
    # Cancelling a cancelled job is a state error, exit 1.
    code, _, err = cli("job", "cancel", "1", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "job_transition_invalid"


def test_cli_validation_and_actor_errors(cli) -> None:
    seed_on_hire(cli)
    code, _, err = cli("crew", "add", "--name", "Alpha", "--member", "Jo Mercer", as_json=True)
    assert code == 2
    assert json.loads(err)["error"]["code"] == "member_format_invalid"
    code, _, err = cli(
        "inspection",
        "record",
        "--hire-id",
        "1",
        "--date",
        "2026-01-09",
        "--result",
        "fail",
        "--defect",
        "Missing ties",
        as_json=True,
    )
    assert code == 2
    assert json.loads(err)["error"]["code"] == "defect_format_invalid"
    code, _, err = cli("crew", "add", "--name", "Alpha", actor=None, as_json=True)
    assert code == 2
    assert json.loads(err)["error"]["code"] == "actor_required"
    code, out, _ = cli("crew", "list")
    assert code == 0
    assert out.strip() == "(none)"
