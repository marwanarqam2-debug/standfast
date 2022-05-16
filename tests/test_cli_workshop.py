"""CLI end-to-end: repair orders, maintenance and workshop reports."""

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


def seed_damaged(cli) -> None:
    assert cli("init")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "BOARD-225",
            "--name",
            "Scaffold board",
            "--category",
            "board",
            "--stock",
            "50",
            "--replacement-cost",
            "24.00",
        )[0]
        == 0
    )
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "PIN-01",
            "--name",
            "End pin",
            "--category",
            "fitting",
            "--stock",
            "20",
            "--replacement-cost",
            "1.50",
        )[0]
        == 0
    )
    # Damage arrives via a hire return in real life; seed the pool by
    # adjusting through the database the CLI created is not possible,
    # so use a hire: create customer, hire, reserve, dispatch, return.
    assert cli("customer", "add", "--name", "Acme")[0] == 0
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
    assert cli("hire", "add-line", "1", "--sku", "BOARD-225", "--quantity", "20")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("hire", "dispatch", "1")[0] == 0
    assert (
        cli(
            "hire",
            "return",
            "1",
            "--sku",
            "BOARD-225",
            "--returned",
            "14",
            "--damaged",
            "6",
            "--date",
            "2026-01-20",
        )[0]
        == 0
    )


def test_repair_order_cli_flow(cli) -> None:
    seed_damaged(cli)
    code, out, _ = cli(
        "repair-order",
        "raise",
        "--sku",
        "BOARD-225",
        "--quantity",
        "6",
        "--fault",
        "split ends",
        "--source",
        "hire",
        "--hire-id",
        "1",
        "--priority",
        "high",
        "--labour-rate",
        "45.00",
        "--date",
        "2026-01-21",
        as_json=True,
    )
    assert code == 0
    order = json.loads(out)
    assert order["reference"] == "RO-000001"
    assert order["status"] == "queued"
    assert cli("repair-order", "start", "1", "--date", "2026-01-22")[0] == 0
    assert cli("repair-order", "add-part", "1", "--sku", "PIN-01", "--quantity", "6")[0] == 0
    assert cli("repair-order", "labour", "1", "--minutes", "90")[0] == 0
    code, out, _ = cli("repair-order", "show", "1", as_json=True)
    order = json.loads(out)
    assert order["parts_cost_cents"] == 900
    assert order["labour_cost_cents"] == 6750
    assert order["total_cost_cents"] == 7650
    code, out, _ = cli("repair-order", "complete", "1", "--date", "2026-01-24", as_json=True)
    assert json.loads(out)["outcome"] == "repaired"
    code, out, _ = cli("component", "show", "BOARD-225", as_json=True)
    component = json.loads(out)
    assert component["stock_damaged"] == 0
    assert component["available"] == 50
    code, out, _ = cli("repair-order", "list", "--status", "completed")
    assert "RO-000001" in out
    # No damaged stock left to raise against: conflict, exit 1.
    code, _, err = cli(
        "repair-order",
        "raise",
        "--sku",
        "BOARD-225",
        "--quantity",
        "1",
        "--fault",
        "split",
    )
    assert code == 1
    assert "repair_exceeds_damaged" in err


def test_workshop_reports_cli(cli) -> None:
    seed_damaged(cli)
    assert (
        cli(
            "repair-order",
            "raise",
            "--sku",
            "BOARD-225",
            "--quantity",
            "2",
            "--fault",
            "split",
            "--priority",
            "urgent",
            "--date",
            "2026-01-21",
            "--labour-rate",
            "45.00",
        )[0]
        == 0
    )
    assert (
        cli(
            "repair-order",
            "raise",
            "--sku",
            "BOARD-225",
            "--quantity",
            "2",
            "--fault",
            "warped",
            "--priority",
            "low",
            "--date",
            "2026-01-21",
        )[0]
        == 0
    )
    code, out, _ = cli("report", "repair-queue", "--as-of", "2026-01-25", as_json=True)
    queue = json.loads(out)
    assert [row["priority"] for row in queue] == ["urgent", "low"]
    assert queue[0]["age_days"] == 4
    assert cli("repair-order", "start", "1", "--date", "2026-01-22")[0] == 0
    assert cli("repair-order", "labour", "1", "--minutes", "240")[0] == 0
    code, out, _ = cli("report", "repair-vs-replacement", as_json=True)
    rows = json.loads(out)
    assert rows[0]["reference"] == "RO-000001"
    assert rows[0]["verdict"] == "exceeds_replacement"  # 180.00 vs 48.00
    code, out, _ = cli("report", "repair-vs-replacement", "--only-exceeds")
    assert "RO-000001" in out
    assert "RO-000002" not in out
    assert (
        cli(
            "repair-order",
            "scrap",
            "2",
            "--reason",
            "warped beyond use",
            "--date",
            "2026-01-23",
        )[0]
        == 0
    )
    code, out, _ = cli("report", "repair-turnaround", as_json=True)
    assert code == 0
    report = json.loads(out)
    assert report["scrapped"]["orders"] == 1
    assert report["scrapped"]["average_days"] == 2.0


def test_maintenance_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("vehicle", "add", "--registration", "SF24 ABC", "--payload-kg", "3500")[0] == 0
    code, out, _ = cli(
        "maintenance",
        "add",
        "--service",
        "mot",
        "--vehicle-id",
        "1",
        "--safety-critical",
        "--interval-days",
        "365",
        "--last-done",
        "2025-02-01",
        as_json=True,
    )
    assert code == 0
    schedule = json.loads(out)
    assert schedule["next_due_on"] == "2026-02-01"
    assert schedule["safety_critical"] is True
    assert (
        cli(
            "maintenance",
            "add",
            "--service",
            "thorough examination",
            "--equipment",
            "Forklift FL-2",
            "--interval-days",
            "182",
            "--next-due",
            "2026-01-15",
        )[0]
        == 0
    )
    code, out, _ = cli("maintenance", "due", "--as-of", "2026-01-20", as_json=True)
    due = json.loads(out)
    assert [row["service_kind"] for row in due] == ["thorough examination", "mot"]
    assert due[0]["status"] == "overdue"
    assert due[1]["status"] == "due_soon"
    code, out, _ = cli(
        "maintenance",
        "service",
        "1",
        "--date",
        "2026-01-25",
        "--performed-by",
        "City Garage",
        "--odometer-km",
        "81200",
        "--cost",
        "54.85",
        as_json=True,
    )
    updated = json.loads(out)
    assert updated["next_due_on"] == "2027-01-25"
    assert updated["service_record"]["cost_cents"] == 5485
    code, out, _ = cli("maintenance", "records", "1", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, _ = cli("maintenance", "list", "--safety-critical", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, _ = cli("maintenance", "show", "1")
    assert "service_kind=mot" in out
    code, _, err = cli(
        "maintenance",
        "add",
        "--service",
        "mot",
        "--vehicle-id",
        "1",
        "--interval-days",
        "365",
    )
    assert code == 1
    assert "maintenance_schedule_exists" in err


def test_repair_order_cli_transitions(cli) -> None:
    seed_damaged(cli)
    assert (
        cli(
            "repair-order",
            "raise",
            "--sku",
            "BOARD-225",
            "--quantity",
            "3",
            "--fault",
            "split",
            "--date",
            "2026-01-21",
        )[0]
        == 0
    )
    assert cli("repair-order", "reprioritise", "1", "urgent")[0] == 0
    assert cli("repair-order", "start", "1", "--date", "2026-01-22")[0] == 0
    assert cli("repair-order", "await-parts", "1")[0] == 0
    assert cli("repair-order", "resume", "1")[0] == 0
    assert cli("repair-order", "add-part", "1", "--sku", "PIN-01", "--quantity", "3")[0] == 0
    assert cli("repair-order", "remove-part", "1", "--sku", "PIN-01")[0] == 0
    code, out, _ = cli("repair-order", "cancel", "1", "--reason", "not worth it", as_json=True)
    assert code == 0
    assert json.loads(out)["status"] == "cancelled"
