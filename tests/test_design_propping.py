"""Propping take-off: exact grid, capacity tightening, refusals."""

from __future__ import annotations

from fractions import Fraction

import pytest

from standfast.design_temporary import propping_takeoff
from standfast.errors import ValidationError


def test_propping_exact_case() -> None:
    result = propping_takeoff(
        length_m="10", width_m="6", height_m="3", imposed_load_kg_per_m2="500"
    )
    assert result.kind == "propping"
    assert result.geometry["columns"] == 7
    assert result.geometry["rows"] == 5
    assert result.quantity("props") == 35
    assert result.quantity("head_plates") == 35
    assert result.quantity("sole_boards") == 35
    assert result.extras["total_load_kg"] == 30000.0
    assert result.extras["required_props_by_capacity"] == 15
    # Exact fraction, never rounded down into compliance.
    assert result.extras["load_per_prop_fraction"] == "6000/7"
    assert Fraction(30000, 35) == Fraction(6000, 7)
    assert result.extras["prop_utilisation_bp"] == 4286
    assert "not structural certification" in result.disclaimer


def test_propping_grid_tightens_to_capacity() -> None:
    result = propping_takeoff(
        length_m="4",
        width_m="4",
        height_m="7",
        imposed_load_kg_per_m2="5000",
        prop_capacity_kg="1000",
    )
    assert result.quantity("props") == 81
    assert result.extras["load_per_prop_kg"] <= 1000
    assert any("tightened" in warning for warning in result.warnings)
    assert any("buckling" in warning for warning in result.warnings)
    assert any("90%" in warning for warning in result.warnings)


def test_propping_spacing_boundary_exact_fit() -> None:
    # 3.6 m at 1.8 m spacing is exactly two bays, three columns.
    result = propping_takeoff(
        length_m="3.6", width_m="3.6", height_m="2", imposed_load_kg_per_m2="100"
    )
    assert result.geometry["columns"] == 3
    assert result.geometry["rows"] == 3
    assert result.geometry["actual_spacing_length_m"] == 1.8


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        (
            {"length_m": "0", "width_m": "4", "height_m": "3", "imposed_load_kg_per_m2": "5"},
            "dimension_out_of_range",
        ),
        (
            {
                "length_m": "4",
                "width_m": "4",
                "height_m": "3",
                "imposed_load_kg_per_m2": "5",
                "prop_capacity_kg": "10",
            },
            "dimension_out_of_range",
        ),
        (
            {"length_m": "4", "width_m": "4", "height_m": "3", "imposed_load_kg_per_m2": "lots"},
            "dimension_invalid",
        ),
    ],
)
def test_propping_invalid_input(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        propping_takeoff(**kwargs)  # type: ignore[arg-type]
    assert excinfo.value.code == code
