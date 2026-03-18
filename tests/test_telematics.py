"""Telematics: exact parsing, plausibility, import, journeys, idle."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.store import Database
from standfast.telematics import (
    list_pings,
    parse_latitude,
    parse_longitude,
    parse_speed,
    record_ping,
    straight_line_metres,
)
from standfast.telematics_import import import_pings_csv, import_pings_file
from standfast.telematics_reports import idle_report, journeys, telematics_summary
from standfast.workforce import create_vehicle


@pytest.fixture
def vehicle(db: Database, actor: str) -> dict:
    return create_vehicle(db, actor=actor, registration="AB12 CDE", capacity_kg=3500)


def _ping(db: Database, actor: str, vehicle_id: int, **overrides: object) -> dict:
    fields: dict[str, object] = {
        "vehicle_id": vehicle_id,
        "recorded_at": datetime(2027, 1, 5, 8, 0),
        "odometer_km": 10000,
        "latitude": "51.500000",
        "longitude": "-0.120000",
    }
    fields.update(overrides)
    return record_ping(db, actor=actor, **fields)  # type: ignore[arg-type]


def test_exact_decimal_parsing() -> None:
    assert parse_latitude("51.5") == 51_500_000
    assert parse_longitude("-0.123456") == -123_456
    assert parse_speed("42.5") == 425
    with pytest.raises(ValidationError):
        parse_latitude("51.1234567")
    with pytest.raises(ValidationError):
        parse_latitude("91")
    with pytest.raises(ValidationError):
        parse_speed("42.55")
    with pytest.raises(ValidationError):
        parse_speed("161")
    # One degree of latitude is about 111 km.
    assert 110_000 < straight_line_metres(0, 0, 1_000_000, 0) < 112_000


def test_ping_record_and_duplicate(db: Database, actor: str, vehicle: dict) -> None:
    ping = _ping(db, actor, vehicle["id"], speed_kmh="0", ignition=True)
    assert ping["latitude"] == "51.500000" and ping["ignition_on"] is True
    with pytest.raises(ConflictError):
        _ping(db, actor, vehicle["id"])
    assert len(list_pings(db, vehicle_id=vehicle["id"])) == 1


def test_plausibility_odometer_speed_and_straight_line(
    db: Database, actor: str, vehicle: dict
) -> None:
    _ping(db, actor, vehicle["id"])
    with pytest.raises(ValidationError) as raised:  # odometer backwards
        _ping(db, actor, vehicle["id"], recorded_at=datetime(2027, 1, 5, 9, 0), odometer_km=9999)
    assert raised.value.code == "telematics_implausible"
    with pytest.raises(ValidationError):  # 200 km in an hour
        _ping(db, actor, vehicle["id"], recorded_at=datetime(2027, 1, 5, 9, 0), odometer_km=10200)
    with pytest.raises(ValidationError):  # moved ~111 km, odometer claims 1
        _ping(
            db,
            actor,
            vehicle["id"],
            recorded_at=datetime(2027, 1, 5, 10, 0),
            odometer_km=10001,
            latitude="52.500000",
        )
    ok = _ping(
        db,
        actor,
        vehicle["id"],
        recorded_at=datetime(2027, 1, 5, 9, 0),
        odometer_km=10060,
        latitude="51.900000",
    )
    assert ok["odometer_km"] == 10060
    # Inserting before the first ping checks the following leg too.
    with pytest.raises(ValidationError):
        _ping(db, actor, vehicle["id"], recorded_at=datetime(2027, 1, 5, 7, 0), odometer_km=10050)


CSV = """registration,recorded_at,odometer_km,latitude,longitude,speed_kmh,ignition
AB12 CDE,2027-01-05T08:00,10000,51.500000,-0.120000,0,on
AB12 CDE,2027-01-05T08:30,10020,51.650000,-0.120000,40.0,on
XX99 ZZZ,2027-01-05T08:30,10020,51.650000,-0.120000,,
AB12 CDE,2027-01-05T09:00,10010,51.700000,-0.120000,,
"""


def test_csv_import_partial_and_dry_run(db: Database, actor: str, vehicle: dict) -> None:
    dry = import_pings_csv(db, actor=actor, content=CSV, dry_run=True)
    assert dry["imported"] == 2 and dry["failed"] == 2 and dry["exit_code"] == 1
    assert list_pings(db) == []
    report = import_pings_csv(db, actor=actor, content=CSV)
    assert report["imported"] == 2 and report["failed"] == 2
    assert [error["row"] for error in report["errors"]] == [4, 5]
    assert report["errors"][0]["code"] == "vehicle_not_found"
    assert report["errors"][1]["code"] == "telematics_implausible"
    assert len(list_pings(db)) == 2
    with pytest.raises(ValidationError):
        import_pings_csv(db, actor=actor, content="registration,surprise\nAB12 CDE,x\n")
    with pytest.raises(NotFoundError):
        import_pings_file(db, actor=actor, path="/nonexistent/pings.csv")


def test_journeys_idle_and_summary(db: Database, actor: str, vehicle: dict) -> None:
    import_pings_csv(db, actor=actor, content=CSV)
    _ping(
        db,
        actor,
        vehicle["id"],
        recorded_at=datetime(2027, 1, 5, 9, 0),
        odometer_km=10020,
        latitude="51.650000",
        speed_kmh="0",
        ignition=True,
    )
    _ping(
        db,
        actor,
        vehicle["id"],
        recorded_at=datetime(2027, 1, 5, 9, 20),
        odometer_km=10020,
        latitude="51.650000",
        speed_kmh="0",
        ignition=False,
    )
    _ping(
        db,
        actor,
        vehicle["id"],
        recorded_at=datetime(2027, 1, 5, 12, 0),
        odometer_km=10035,
        latitude="51.750000",
        ignition=True,
    )
    found = journeys(db, vehicle_id=vehicle["id"])
    assert len(found) == 2
    assert found[0]["distance_km"] == 20 and found[0]["duration_minutes"] == 80
    assert found[0]["average_kmh"] == 15.0
    assert found[1]["pings"] == 1 and found[1]["average_kmh"] is None
    idle = idle_report(db, vehicle_id=vehicle["id"])
    # 08:00-08:30 stationary ignition on (30) + 09:00-09:20 (20).
    assert idle["idle_minutes"] == 50
    assert idle["vehicles"][0]["idle_bp"] is not None
    summary = telematics_summary(db, as_of=date(2027, 1, 20), stale_days=7)
    assert summary["pings"] == 5 and summary["stale_vehicles"] == 1
    row = summary["vehicles"][0]
    assert row["days_since_ping"] == 15 and row["stale"] is True
    fresh = telematics_summary(db, as_of=date(2027, 1, 6), stale_days=7)
    assert fresh["stale_vehicles"] == 0
