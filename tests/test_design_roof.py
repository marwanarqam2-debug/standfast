"""Temporary roof take-off: exact case, warnings, refusals."""

from __future__ import annotations

import pytest

from standfast.design_temporary import temporary_roof_takeoff
from standfast.errors import ValidationError


def test_temporary_roof_exact_case() -> None:
    result = temporary_roof_takeoff(span_m="10", length_m="20")
    assert result.kind == "temporary_roof"
    assert result.geometry == {
        "bays": 10,
        "frames": 11,
        "ridge_height_m": 7.34,
        "rafter_length_m": 5.176,
        "purlin_rows_per_slope": 5,
    }
    assert result.quantity("standards") == 22
    assert result.quantity("roof_beams") == 11
    assert result.quantity("rafters") == 22
    assert result.quantity("purlins") == 100
    # Slope area 207.06 m2 in whole 3 m2 sheets rounds up to 70.
    assert result.quantity("sheeting_sheets") == 70
    assert result.extras["wind_uplift_kg_estimate"] == 10193.7
    assert result.extras["uplift_pressure_kpa_assumed"] == 0.5
    assert "wind uplift" in result.warnings[0]
    assert "not structural certification" in result.disclaimer


def test_temporary_roof_tarpaulin_and_low_pitch_warn() -> None:
    result = temporary_roof_takeoff(
        span_m="6", length_m="6", pitch_degrees="8", sheeting="tarpaulin"
    )
    assert result.quantity("sheeting_sheets") == 2
    assert any("pond" in warning for warning in result.warnings)
    assert any("tarpaulin" in warning for warning in result.warnings)


def test_temporary_roof_wide_span_warns() -> None:
    result = temporary_roof_takeoff(span_m="20", length_m="10")
    assert any("bespoke design" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"span_m": "1", "length_m": "10"}, "dimension_out_of_range"),
        ({"span_m": "10", "length_m": "10", "pitch_degrees": "2"}, "dimension_out_of_range"),
        ({"span_m": "10", "length_m": "10", "sheeting": "glass"}, "sheeting_invalid"),
        ({"span_m": "wide", "length_m": "10"}, "dimension_invalid"),
    ],
)
def test_temporary_roof_invalid_input(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        temporary_roof_takeoff(**kwargs)  # type: ignore[arg-type]
    assert excinfo.value.code == code


@pytest.mark.parametrize(
    "kwargs",
    [
        {"span_m": "2", "length_m": "2", "pitch_degrees": "5"},
        {"span_m": "30", "length_m": "60", "pitch_degrees": "45"},
        {"span_m": "10", "length_m": "10", "eaves_height_m": "30", "bay_length_m": "3"},
    ],
)
def test_temporary_roof_bounds_are_inclusive(kwargs: dict[str, str]) -> None:
    assert temporary_roof_takeoff(**kwargs).quantity("standards") > 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"span_m": "1.99", "length_m": "10"},
        {"span_m": "30.01", "length_m": "10"},
        {"span_m": "10", "length_m": "10", "pitch_degrees": "4.9"},
        {"span_m": "10", "length_m": "10", "pitch_degrees": "45.1"},
        {"span_m": "10", "length_m": "10", "bay_length_m": "0.9"},
    ],
)
def test_temporary_roof_out_of_range_refused(kwargs: dict[str, str]) -> None:
    with pytest.raises(ValidationError) as excinfo:
        temporary_roof_takeoff(**kwargs)
    assert excinfo.value.code == "dimension_out_of_range"
