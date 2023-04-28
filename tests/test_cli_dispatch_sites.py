"""CLI end-to-end for dispatch and site operations."""

from __future__ import annotations

import json
from datetime import date

from standfast.catalogue import create_component, create_customer, create_site
from standfast.cli import main
from standfast.deliveries import plan_delivery
from standfast.dispatch import set_grid
from standfast.hires import add_line, create_hire, reserve_hire
from standfast.store import Database
from standfast.workforce import add_crew_member, create_crew, create_vehicle
from standfast.yards import create_yard

DAY = date(2026, 3, 2)


def run(capsys, db_path: str, *argv: str) -> tuple[int, object]:
    code = main(["--db", db_path, "--actor", "sam", "--json", *argv])
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def seed(db_path: str) -> dict:
    db = Database(db_path)
    db.initialise()
    yard = create_yard(db, actor="sam", name="Main Yard")
    set_grid(db, actor="sam", kind="yard", record_id=int(yard["id"]), x_metres=0, y_metres=0)
    customer = create_customer(db, actor="sam", name="Acme", credit_limit_cents=10_000_000)
    site = create_site(db, actor="sam", customer_id=int(customer["id"]), name="Tower A")
    set_grid(db, actor="sam", kind="site", record_id=int(site["id"]), x_metres=3000, y_metres=0)
    create_component(
        db,
        actor="sam",
        sku="BOARD-225",
        name="Board",
        category="board",
        stock_total=100,
        weight_grams=12_000,
    )
    vehicle = create_vehicle(db, actor="sam", registration="AB12", payload_kg=3500)
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(db, actor="sam", crew_id=int(crew["id"]), name="Jo", role="driver")
    hire = create_hire(
        db,
        actor="sam",
        customer_id=int(customer["id"]),
        site_id=int(site["id"]),
        start_date=DAY,
        expected_end_date=date(2026, 3, 30),
    )
    add_line(db, actor="sam", hire_id=int(hire["id"]), sku="BOARD-225", quantity=10)
    reserve_hire(db, actor="sam", hire_id=int(hire["id"]))
    delivery = plan_delivery(
        db,
        actor="sam",
        kind="delivery",
        hire_id=int(hire["id"]),
        scheduled_date=DAY,
        window_start="08:00",
        window_end="12:00",
    )
    return {
        "yard_id": int(yard["id"]),
        "site_id": int(site["id"]),
        "vehicle_id": int(vehicle["id"]),
        "member_id": int(crew["members"][0]["id"]),
        "crew_id": int(crew["id"]),
        "hire_id": int(hire["id"]),
        "delivery_id": int(delivery["id"]),
        "customer_id": int(customer["id"]),
    }


def test_dispatch_cli_flow(capsys, tmp_path) -> None:
    db_path = str(tmp_path / "yard.db")
    ids = seed(db_path)
    code, route = run(
        capsys,
        db_path,
        "route",
        "plan",
        "--date",
        "2026-03-02",
        "--yard-id",
        str(ids["yard_id"]),
        "--deliveries",
        str(ids["delivery_id"]),
        "--vehicle-id",
        str(ids["vehicle_id"]),
        "--driver-id",
        str(ids["member_id"]),
    )
    assert code == 0
    assert route["reference"] == "RTE-000001"  # type: ignore[index]
    code, confirmed = run(capsys, db_path, "route", "confirm", str(route["id"]))  # type: ignore[index]
    assert code == 0 and confirmed["status"] == "confirmed"  # type: ignore[index]
    code, board = run(capsys, db_path, "route", "board", "--date", "2026-03-02")
    assert code == 0 and board["counts"]["routes"] == 1  # type: ignore[index]
    code, fuel = run(
        capsys,
        db_path,
        "fuel",
        "log",
        "--vehicle-id",
        str(ids["vehicle_id"]),
        "--date",
        "2026-03-02",
        "--odometer-km",
        "10000",
        "--litres",
        "50.5",
        "--cost",
        "75.25",
        "--full-tank",
    )
    assert code == 0 and fuel["litres_millilitres"] == 50_500  # type: ignore[index]
    code, hours = run(capsys, db_path, "report", "driver-hours", "--date", "2026-03-02")
    assert code == 0 and hours[0]["within_cap"] is True  # type: ignore[index]


def test_site_cli_flow(capsys, tmp_path) -> None:
    db_path = str(tmp_path / "yard.db")
    ids = seed(db_path)
    code, induction = run(
        capsys,
        db_path,
        "induction",
        "record",
        "--site-id",
        str(ids["site_id"]),
        "--member-id",
        str(ids["member_id"]),
        "--inducted",
        "2026-01-05",
        "--expires",
        "2026-07-05",
        "--by",
        "Site manager",
    )
    assert code == 0 and induction["state"] == "valid"  # type: ignore[index]
    code, check = run(
        capsys,
        db_path,
        "induction",
        "check-crew",
        "--site-id",
        str(ids["site_id"]),
        "--crew-id",
        str(ids["crew_id"]),
        "--date",
        "2026-03-02",
    )
    assert code == 0 and check["inducted"] is True  # type: ignore[index]
    code, item = run(
        capsys,
        db_path,
        "access",
        "register",
        "--site-id",
        str(ids["site_id"]),
        "--kind",
        "key",
        "--label",
        "Gate key",
    )
    assert code == 0
    code, issued = run(
        capsys,
        db_path,
        "access",
        "issue",
        str(item["id"]),  # type: ignore[index]
        "--member-id",
        str(ids["member_id"]),
        "--on",
        "2026-03-02",
    )
    assert code == 0 and issued["state"] == "issued"  # type: ignore[index]
    code, snag = run(
        capsys,
        db_path,
        "snag",
        "raise",
        "--hire-id",
        str(ids["hire_id"]),
        "--title",
        "Toe board missing",
        "--on",
        "2026-03-02",
        "--severity",
        "major",
    )
    assert code == 0 and snag["reference"] == "SNG-000001"  # type: ignore[index]
    code, report = run(capsys, db_path, "report", "snags", "--as-of", "2026-03-02")
    assert code == 0 and report["by_status"]["open"] == 1  # type: ignore[index]
    code, pack = run(
        capsys,
        db_path,
        "document",
        "customer-pack",
        str(ids["customer_id"]),
    )
    assert code == 0 and pack["kind"] == "customer_pack"  # type: ignore[index]
