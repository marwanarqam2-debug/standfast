"""Fleet CLI end to end."""

from __future__ import annotations

import json


def test_fleet_cli_flow(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "crew", "add", "--name", "Alpha", "--member", "Dee Driver:driver", as_json=True
    )
    assert code == 0
    driver_id = json.loads(out)["members"][0]["id"]
    code, out, _ = cli(
        "vehicle", "add", "--registration", "SF24 AAA", "--kind", "truck", as_json=True
    )
    assert code == 0
    vehicle_id = json.loads(out)["id"]
    code, out, _ = cli(
        "fleet",
        "inspect",
        "--vehicle-id",
        str(vehicle_id),
        "--inspector",
        "pat",
        "--inspected-on",
        "2026-12-25",
        "--defect",
        "brakes|critical|pedal to floor",
        "--defect",
        "mirror|minor|scratched",
        as_json=True,
    )
    assert code == 0
    inspection = json.loads(out)
    assert inspection["result"] == "fail"
    assert len(inspection["defects"]) == 2
    code, out, _ = cli("report", "vehicle-defects", "--as-of", "2026-12-26", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["out_of_service"] is True
    defect_id = inspection["defects"][0]["id"]
    code, out, _ = cli(
        "fleet",
        "defect-rectify",
        str(defect_id),
        "--rectified-by",
        "mech",
        "--rectified-on",
        "2026-12-26",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["status"] == "rectified"
    code, out, _ = cli(
        "fleet",
        "licence-add",
        "--member-id",
        str(driver_id),
        "--category",
        "C",
        "--licence-number",
        "LIC-2",
        "--issued-on",
        "2020-01-01",
        "--expires-on",
        "2030-01-01",
        as_json=True,
    )
    assert code == 0
    code, out, _ = cli("report", "licences", "--as-of", "2026-12-25", as_json=True)
    assert code == 0
    assert json.loads(out)[0]["state"] == "current"
    code, out, _ = cli(
        "report",
        "vehicle-cost",
        "--period-start",
        "2026-12-01",
        "--period-end",
        "2026-12-31",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)[0]["registration"] == "SF24 AAA"


def test_fleet_cli_bad_defect_format(cli) -> None:
    assert cli("init")[0] == 0
    code, _, err = cli(
        "fleet",
        "inspect",
        "--vehicle-id",
        "1",
        "--inspector",
        "pat",
        "--defect",
        "brakes-critical",
    )
    assert code == 2
    assert "item|severity|description" in err
