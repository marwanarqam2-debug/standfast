"""CLI end-to-end: yards, locations, component locations, deliveries."""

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


def seed_stock(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("yard", "add", "--name", "North Yard")[0] == 0
    assert cli("location", "add", "--yard-id", "1", "--code", "A1", "--capacity", "100")[0] == 0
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
            "100",
            "--weight-grams",
            "12000",
        )[0]
        == 0
    )


def test_yard_and_location_cli_json(cli) -> None:
    seed_stock(cli)
    code, out, _ = cli("yard", "list", as_json=True)
    assert code == 0
    yards = json.loads(out)
    assert yards[0]["name"] == "North Yard"
    assert yards[0]["location_count"] == 1
    code, out, _ = cli("location", "show", "1", as_json=True)
    location = json.loads(out)
    assert location["code"] == "A1"
    assert location["capacity_remaining"] == 100
    code, out, _ = cli("location", "list", "--yard-id", "1")
    assert code == 0
    assert "code=A1" in out
    code, out, _ = cli("yard", "show", "1")
    assert "name=North Yard" in out


def test_yard_location_cli_errors_and_status(cli) -> None:
    seed_stock(cli)
    code, _, err = cli("yard", "add", "--name", "North Yard", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "yard_exists"
    code, _, err = cli("yard", "show", "999", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "yard_not_found"
    code, _, _ = cli("yard", "add", "--name", "South Yard", actor=None)
    assert code == 2  # actor required for mutations
    assert cli("location", "status", "1", "blocked")[0] == 0
    code, out, _ = cli("location", "list", "--status", "blocked", as_json=True)
    assert len(json.loads(out)) == 1
    assert cli("location", "status", "1", "active")[0] == 0
    assert cli("yard", "add", "--name", "South Yard")[0] == 0
    assert cli("yard", "status", "2", "closed")[0] == 0
    code, out, _ = cli("yard", "list", "--status", "closed", as_json=True)
    assert [y["name"] for y in json.loads(out)] == ["South Yard"]


def test_component_location_cli_flow(cli) -> None:
    seed_stock(cli)
    code, out, _ = cli(
        "component-location",
        "put-away",
        "--sku",
        "BOARD-225",
        "--location-id",
        "1",
        "--quantity",
        "60",
        as_json=True,
    )
    assert code == 0
    row = json.loads(out)
    assert row["quantity"] == 60
    assert row["unlocated"] == 40
    assert cli("location", "add", "--yard-id", "1", "--code", "RACK-3", "--kind", "rack")[0] == 0
    code, out, _ = cli(
        "component-location",
        "move",
        "--sku",
        "BOARD-225",
        "--from-location-id",
        "1",
        "--to-location-id",
        "2",
        "--quantity",
        "25",
        as_json=True,
    )
    assert json.loads(out)["location_code"] == "RACK-3"
    code, out, _ = cli(
        "component-location",
        "pick",
        "--sku",
        "BOARD-225",
        "--location-id",
        "1",
        "--quantity",
        "35",
        as_json=True,
    )
    assert json.loads(out)["quantity"] == 0
    code, out, _ = cli("component-location", "list", "--sku", "BOARD-225", as_json=True)
    rows = json.loads(out)
    assert len(rows) == 1
    assert rows[0]["quantity"] == 25
    code, _, err = cli(
        "component-location",
        "put-away",
        "--sku",
        "BOARD-225",
        "--location-id",
        "1",
        "--quantity",
        "76",
        as_json=True,
    )
    assert code == 1  # only 75 unlocated
    assert json.loads(err)["error"]["code"] == "location_exceeds_stock"


def test_yard_reports_cli(cli) -> None:
    seed_stock(cli)
    assert (
        cli(
            "component-location",
            "put-away",
            "--sku",
            "BOARD-225",
            "--location-id",
            "1",
            "--quantity",
            "100",
        )[0]
        == 0
    )
    code, out, _ = cli("report", "stock-by-location", as_json=True)
    assert code == 0
    report = json.loads(out)
    assert report[0]["stock"][0]["quantity"] == 100
    code, out, _ = cli("report", "stock-by-location")
    assert "stock sku=BOARD-225" in out
    code, out, _ = cli("report", "reconciliation", "--discrepancies-only", as_json=True)
    assert json.loads(out) == []
    # Hire for the pick list.
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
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
    assert cli("hire", "add-line", "1", "--sku", "BOARD-225", "--quantity", "50")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    code, out, _ = cli("report", "pick-list", "1", as_json=True)
    result = json.loads(out)
    assert result["total_shortfall"] == 0
    assert result["lines"][0]["allocations"][0]["location_code"] == "A1"
    code, out, _ = cli("report", "pick-list", "1")
    assert "allocation" in out
    code, _, err = cli("report", "pick-list", "999", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "hire_not_found"


def seed_hire_cli(cli) -> None:
    seed_stock(cli)
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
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
    assert cli("hire", "add-line", "1", "--sku", "BOARD-225", "--quantity", "50")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert (
        cli(
            "crew",
            "add",
            "--name",
            "Alpha",
            "--member",
            "Dee Driver:driver",
        )[0]
        == 0
    )
    assert (
        cli(
            "vehicle",
            "add",
            "--registration",
            "SF24 ABC",
            "--kind",
            "flatbed",
            "--capacity-kg",
            "3500",
        )[0]
        == 0
    )


def test_delivery_plan_list_show_load_plan_cli(cli) -> None:
    seed_hire_cli(cli)
    code, out, _ = cli(
        "delivery",
        "plan",
        "--kind",
        "delivery",
        "--hire-id",
        "1",
        "--vehicle-id",
        "1",
        "--driver-member-id",
        "1",
        "--from-yard-id",
        "1",
        "--date",
        "2026-01-05",
        "--window-start",
        "08:00",
        "--window-end",
        "10:00",
        "--distance-km",
        "12.5",
        as_json=True,
    )
    assert code == 0
    delivery = json.loads(out)
    assert delivery["reference"] == "DLV-000001"
    assert delivery["charge_cents"] == 5000 + 1875
    assert delivery["lines"][0]["quantity"] == 50
    code, out, _ = cli("delivery", "list", "--status", "planned", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, _ = cli("delivery", "show", "1")
    assert "reference=DLV-000001" in out
    code, out, _ = cli("delivery", "load-plan", "1", as_json=True)
    result = json.loads(out)
    assert result["fits"] is True
    assert result["total_weight_grams"] == 600000
    code, _, err = cli("delivery", "show", "999", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "delivery_not_found"


def test_delivery_plan_cli_validation(cli) -> None:
    seed_hire_cli(cli)
    code, _, err = cli(
        "delivery",
        "plan",
        "--kind",
        "delivery",
        "--hire-id",
        "1",
        "--date",
        "2026-01-05",
        "--window-start",
        "08:00",
        "--window-end",
        "10:00",
        "--line",
        "BOARD-225",
        as_json=True,
    )
    assert code == 2
    assert json.loads(err)["error"]["code"] == "delivery_line_format_invalid"
    code, _, err = cli(
        "delivery",
        "plan",
        "--kind",
        "delivery",
        "--hire-id",
        "1",
        "--date",
        "2026-01-05",
        "--window-start",
        "08:00",
        "--window-end",
        "10:00",
        "--distance-km",
        "1.0001",
        as_json=True,
    )
    assert code == 2
    assert json.loads(err)["error"]["code"] == "distance_fractional_metre"
    code, out, _ = cli(
        "delivery",
        "plan",
        "--kind",
        "delivery",
        "--hire-id",
        "1",
        "--date",
        "2026-01-05",
        "--window-start",
        "08:00",
        "--window-end",
        "10:00",
        "--line",
        "BOARD-225:10",
        "--base-charge",
        "40.00",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["charge_cents"] == 4000


def _planned_delivery_cli(cli) -> None:
    seed_hire_cli(cli)
    assert (
        cli(
            "delivery",
            "plan",
            "--kind",
            "delivery",
            "--hire-id",
            "1",
            "--vehicle-id",
            "1",
            "--driver-member-id",
            "1",
            "--date",
            "2026-01-05",
            "--window-start",
            "08:00",
            "--window-end",
            "10:00",
            "--distance-km",
            "10",
        )[0]
        == 0
    )


def test_delivery_lifecycle_cli_flow(cli) -> None:
    _planned_delivery_cli(cli)
    code, out, _ = cli("delivery", "load", "1", as_json=True)
    assert json.loads(out)["status"] == "loaded"
    assert cli("delivery", "unload", "1")[0] == 0
    assert cli("delivery", "load", "1", "--loaded-line", "BOARD-225:50")[0] == 0
    code, out, _ = cli("delivery", "dispatch", "1", as_json=True)
    assert json.loads(out)["status"] == "in_transit"
    code, out, _ = cli(
        "delivery",
        "complete",
        "1",
        "--received-by",
        "Jo Mercer",
        "--condition",
        "BOARD-225:all sound",
        "--waiting-minutes",
        "31",
        as_json=True,
    )
    completed = json.loads(out)
    assert completed["status"] == "delivered"
    assert completed["charge_cents"] == 5000 + 1500 + 1250
    code, out, _ = cli("delivery", "note", "1")
    assert code == 0
    assert "Delivery Note DLV-000001" in out
    assert "Received by: Jo Mercer" in out
    code, out, _ = cli("delivery", "note", "1", as_json=True)
    assert json.loads(out)["proof"]["received_by"] == "Jo Mercer"
    code, _, err = cli("delivery", "complete", "1", "--received-by", "Jo", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "delivery_transition_invalid"


def test_delivery_fail_cancel_reschedule_cli(cli) -> None:
    _planned_delivery_cli(cli)
    code, out, _ = cli(
        "delivery",
        "reschedule",
        "1",
        "--date",
        "2026-01-06",
        "--window-start",
        "13:00",
        "--window-end",
        "15:00",
        as_json=True,
    )
    assert json.loads(out)["scheduled_date"] == "2026-01-06"
    code, out, _ = cli("delivery", "cancel", "1", "--reason", "Customer postponed", as_json=True)
    assert json.loads(out)["status"] == "cancelled"
    # A second delivery that fails on the road.
    assert (
        cli(
            "delivery",
            "plan",
            "--kind",
            "delivery",
            "--hire-id",
            "1",
            "--vehicle-id",
            "1",
            "--driver-member-id",
            "1",
            "--date",
            "2026-01-07",
            "--window-start",
            "08:00",
            "--window-end",
            "10:00",
        )[0]
        == 0
    )
    assert cli("delivery", "load", "2")[0] == 0
    assert cli("delivery", "dispatch", "2")[0] == 0
    code, out, _ = cli(
        "delivery",
        "fail",
        "2",
        "--reason",
        "Gate locked",
        "--waiting-minutes",
        "45",
        as_json=True,
    )
    assert code == 0
    failed = json.loads(out)
    assert failed["status"] == "failed"
    assert failed["failed_reason"] == "Gate locked"
    assert failed["waiting_charge_cents"] == 1250


def test_vehicle_payload_cli(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "vehicle",
        "add",
        "--registration",
        "SF24 ABC",
        "--payload-kg",
        "7500",
        "--volume-litres",
        "18000",
        as_json=True,
    )
    assert code == 0
    vehicle = json.loads(out)
    assert vehicle["payload_kg"] == 7500
    assert vehicle["capacity_kg"] == 7500
    assert vehicle["volume_litres"] == 18000
    code, _, err = cli(
        "vehicle",
        "add",
        "--registration",
        "SF24 XYZ",
        "--capacity-kg",
        "3500",
        "--payload-kg",
        "3000",
        as_json=True,
    )
    assert code == 2
    assert json.loads(err)["error"]["code"] == "vehicle_capacity_mismatch"
