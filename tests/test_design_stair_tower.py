"""Stair tower take-off: treads, landings, perimeter guardrails."""

from __future__ import annotations

import json

import pytest

from standfast.design_structures import stair_tower_takeoff
from standfast.errors import ValidationError


def test_stair_tower_exact_case() -> None:
    # 6 m high, 2 m lifts: 3 lifts, 10 treads per flight, 4 corners.
    result = stair_tower_takeoff(height_m="6")
    assert result.kind == "stair_tower"
    assert result.geometry["lifts"] == 3
    assert result.geometry["treads_per_flight"] == 10
    assert result.quantity("stair_treads") == 30
    assert result.quantity("standards") == 12
    assert result.quantity("gates") == 1
    assert result.quantity("ties") == 3
    assert result.quantity("diagonal_bracing") == 12
    assert any("access (light)" in warning for warning in result.warnings)
    json.dumps(result.as_dict())


def test_stair_tower_switchback_doubles_flights() -> None:
    result = stair_tower_takeoff(height_m="6", flights_per_lift=2)
    assert result.quantity("stair_treads") == 60
    assert result.geometry["flights"] == 6


def test_stair_tower_long_footprint_adds_standards() -> None:
    result = stair_tower_takeoff(height_m="4", length_m="5")
    assert result.geometry["standard_positions"] == 6


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"height_m": "6", "width_m": "1.0"}, "dimension_out_of_range"),
        ({"height_m": "6", "flights_per_lift": 3}, "flights_per_lift_invalid"),
        ({"height_m": "0"}, "dimension_out_of_range"),
    ],
)
def test_stair_tower_invalid_input(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        stair_tower_takeoff(**kwargs)  # type: ignore[arg-type]
    assert excinfo.value.code == code
