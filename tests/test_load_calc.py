"""Load arithmetic exactness: bearing, spreader, ties, wind."""

from __future__ import annotations

import pytest

from standfast.errors import ValidationError
from standfast.load_calc import leg_bearing, run_load_check, wind_ties


def test_leg_bearing_exact() -> None:
    result = leg_bearing(total_load_kg="10000", leg_count=10, ground_bearing_kpa="100")
    assert result["leg_load_kg"] == "1000"
    assert result["leg_load_kn"] == "9.80665"
    assert result["required_spreader_area_m2"] == "0.0980665"
    assert result["required_spreader_side_mm"] == 350  # 313.15 mm up to 50 mm step
    assert result["assessed_spreader_side_mm"] == 350
    assert result["utilisation_bp"] == 8005
    assert result["bearing_pass"] is True


def test_proposed_spreader_can_fail() -> None:
    result = leg_bearing(
        total_load_kg="10000",
        leg_count=10,
        ground_bearing_kpa="100",
        proposed_spreader_side_mm=300,
    )
    assert result["bearing_pass"] is False
    assert result["utilisation_bp"] > 10000
    exact = leg_bearing(
        total_load_kg="10000",
        leg_count=10,
        ground_bearing_kpa="100",
        proposed_spreader_side_mm=350,
    )
    assert exact["bearing_pass"] is True


def test_wind_ties_exact() -> None:
    result = wind_ties(
        facade_area_m2="100",
        wind_speed_ms="20",
        solidity_bp=5000,
        tie_duty_class="medium",
        tie_count=2,
    )
    assert result["wind_pressure_pa"] == "245.2"
    assert result["wind_force_kn"] == "12.26"
    assert result["tie_allowable_kn"] == "6.25"
    assert result["required_ties"] == 2
    assert result["tie_pass"] is True
    short = wind_ties(
        facade_area_m2="100",
        wind_speed_ms="20",
        solidity_bp=5000,
        tie_duty_class="medium",
        tie_count=1,
    )
    assert short["tie_pass"] is False
    calm = wind_ties(
        facade_area_m2="100",
        wind_speed_ms="0",
        solidity_bp=10000,
        tie_duty_class="light",
        tie_count=0,
    )
    assert calm["required_ties"] == 0
    assert calm["tie_pass"] is True


def test_invalid_inputs_refused_not_clamped() -> None:
    with pytest.raises(ValidationError):
        leg_bearing(total_load_kg="0", leg_count=10, ground_bearing_kpa="100")
    with pytest.raises(ValidationError):
        leg_bearing(total_load_kg="100", leg_count=0, ground_bearing_kpa="100")
    with pytest.raises(ValidationError):
        leg_bearing(total_load_kg="heavy", leg_count=10, ground_bearing_kpa="100")
    with pytest.raises(ValidationError):
        wind_ties(
            facade_area_m2="100",
            wind_speed_ms="-1",
            solidity_bp=5000,
            tie_duty_class="medium",
            tie_count=2,
        )
    with pytest.raises(ValidationError):
        wind_ties(
            facade_area_m2="100",
            wind_speed_ms="20",
            solidity_bp=10001,
            tie_duty_class="medium",
            tie_count=2,
        )
    with pytest.raises(ValidationError):
        wind_ties(
            facade_area_m2="100",
            wind_speed_ms="20",
            solidity_bp=5000,
            tie_duty_class="enormous",
            tie_count=2,
        )


def test_combined_check_carries_disclaimer() -> None:
    result = run_load_check(
        total_load_kg="10000",
        leg_count=10,
        ground_bearing_kpa="100",
        tie_duty_class="medium",
        tie_count=2,
        facade_area_m2="100",
        wind_speed_ms="20",
        solidity_bp=5000,
    )
    assert result["overall_pass"] is True
    assert "not structural certification" in str(result["disclaimer"]).lower() or (
        "estimating" in str(result["disclaimer"]).lower()
    )
    assert "assumptions" in str(result["assumptions"])
