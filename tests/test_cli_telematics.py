"""CLI: telematics ping, import, journeys, idle, summary."""

from __future__ import annotations

import json
from pathlib import Path


def test_telematics_cli_round_trip(cli, tmp_path: Path) -> None:
    code, _, _ = cli("init")
    assert code == 0
    code, out, err = cli(
        "vehicle",
        "add",
        "--registration",
        "AB12 CDE",
        "--capacity-kg",
        "3500",
        as_json=True,
    )
    assert code == 0, err
    vehicle_id = json.loads(out)["id"]
    code, out, err = cli(
        "telematics",
        "ping-add",
        "--vehicle-id",
        str(vehicle_id),
        "--recorded-at",
        "2027-01-05T08:00",
        "--odometer-km",
        "10000",
        "--latitude",
        "51.500000",
        "--longitude",
        "-0.120000",
        "--speed-kmh",
        "0",
        "--ignition",
        "on",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["latitude"] == "51.500000"
    csv_path = tmp_path / "pings.csv"
    csv_path.write_text(
        "registration,recorded_at,odometer_km,latitude,longitude,speed_kmh,ignition\n"
        "AB12 CDE,2027-01-05T08:30,10020,51.650000,-0.120000,40.0,on\n"
        "AB12 CDE,2027-01-05T09:00,10010,51.700000,-0.120000,,\n",
        encoding="utf-8",
    )
    code, out, _ = cli("telematics", "import", str(csv_path), as_json=True)
    assert code == 1  # partial import is a negative answer
    report = json.loads(out)
    assert report["imported"] == 1 and report["failed"] == 1
    code, out, _ = cli("telematics", "list", "--vehicle-id", str(vehicle_id), as_json=True)
    assert code == 0 and len(json.loads(out)) == 2
    code, out, _ = cli("telematics", "journeys", as_json=True)
    journeys = json.loads(out)
    assert len(journeys) == 1 and journeys[0]["distance_km"] == 20
    code, out, _ = cli("telematics", "idle", as_json=True)
    assert json.loads(out)["idle_minutes"] == 30
    code, out, _ = cli("telematics", "summary", "--as-of", "2027-01-06", as_json=True)
    assert json.loads(out)["pings"] == 2
    code, _, err = cli(
        "telematics",
        "ping-add",
        "--vehicle-id",
        str(vehicle_id),
        "--recorded-at",
        "2027-01-05T09:30",
        "--odometer-km",
        "9999",
        "--latitude",
        "51.650000",
        "--longitude",
        "-0.120000",
    )
    assert code == 2 and "backwards" in err
