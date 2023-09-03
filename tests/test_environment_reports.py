"""Waste diversion arithmetic and carbon estimate labelling."""

from __future__ import annotations

from datetime import date

from tests.test_waste import seed_streams

from standfast.environment_reports import carbon_report, waste_monthly, waste_summary
from standfast.fuel import log_fuel
from standfast.store import Database
from standfast.waste import record_consignment


def test_waste_summary_diversion(db: Database) -> None:
    seed_streams(db)
    record_consignment(
        db,
        actor="sam",
        stream_code="TIMBER-OFFCUTS",
        carrier_name="GreenHaul",
        destination="City Recycling",
        destination_type="recycling",
        weight_grams=750_000,
        consigned_on=date(2026, 2, 1),
        cost_cents=3000,
    )
    record_consignment(
        db,
        actor="sam",
        stream_code="TIMBER-OFFCUTS",
        carrier_name="GreenHaul",
        destination="County Landfill",
        destination_type="landfill",
        weight_grams=250_000,
        consigned_on=date(2026, 2, 10),
        cost_cents=5000,
    )
    summary = waste_summary(db)
    assert summary["total_weight_grams"] == 1_000_000
    assert summary["diversion_rate_bp"] == 7500
    assert summary["landfill_weight_grams"] == 250_000
    monthly = waste_monthly(db)
    assert monthly[0]["month"] == "2026-02"
    empty = waste_summary(db, from_date=date(2027, 1, 1), to_date=date(2027, 1, 31))
    assert empty["diversion_rate_bp"] is None


def test_carbon_estimate(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO vehicles (registration, kind, created_at)"
            " VALUES ('SF-1', 'truck', '2026-01-01T00:00:00+00:00')"
        )
    log_fuel(
        db,
        actor="sam",
        vehicle_id=1,
        logged_on=date(2026, 2, 1),
        odometer_km=1000,
        litres_millilitres=100_000,
        cost_cents=15_000,
        full_tank=True,
    )
    report = carbon_report(db)
    assert report["estimate"] is True
    assert report["diesel_co2_grams_per_litre"] == 2680
    assert report["estimated_co2_grams"] == 268_000
    assert report["by_vehicle"][0]["registration"] == "SF-1"
