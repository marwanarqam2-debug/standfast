"""Birdcage take-off: exact grid arithmetic and loud validation."""

from __future__ import annotations

import json

import pytest

from standfast.design_structures import birdcage_takeoff
from standfast.errors import ValidationError


def test_birdcage_exact_case() -> None:
    # 6 m x 4 m in 2 m bays: 3 x 2 bays, 12 standard positions;
    # 6 m high in 2 m lifts: 3 lifts, top lift boarded.
    result = birdcage_takeoff(length_m="6", width_m="4", height_m="6")
    assert result.kind == "birdcage"
    assert result.geometry == {
        "bays_length": 3,
        "bays_width": 2,
        "lifts": 3,
        "boarded_lifts": 1,
        "standard_positions": 12,
    }
    assert result.quantity("standards") == 36
    # Ledgers both ways: (3*3 + 4*2) per level, 4 levels incl. kicker.
    assert result.quantity("ledgers") == 68
    assert result.quantity("transoms") == 36
    # Boards: 3 bays x ceil(4 / 0.225) = 18 across.
    assert result.quantity("boards") == 54
    # Perimeter is 10 bays: toe boards once, guardrails twice.
    assert result.quantity("toe_boards") == 10
    assert result.quantity("guardrails") == 20
    assert result.quantity("ties") == 0
    assert result.quantity("base_plates") == 12
    assert result.quantity("couplers_sleeve") == 24
    assert result.platform_area_m2 == 24.0
    assert result.imposed_load_kg == 24 * 75
    assert result.total_components == sum(item.quantity for item in result.items)
    assert result.erection_crew_hours > result.dismantle_crew_hours > 0
    assert any("free-standing" in warning for warning in result.warnings)
    assert "not structural certification" in result.disclaimer
    json.dumps(result.as_dict())


def test_birdcage_boarded_lifts_and_load_class() -> None:
    result = birdcage_takeoff(
        length_m="4", width_m="4", height_m="4", boarded=2, load_class_name="heavy"
    )
    assert result.geometry["boarded_lifts"] == 2
    assert result.imposed_load_kg == 16 * 300
    assert result.quantity("boards") == 2 * 2 * 18


def test_birdcage_tall_narrow_warns_about_stability() -> None:
    result = birdcage_takeoff(length_m="2", width_m="2", height_m="10")
    assert any("smaller base dimension" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"length_m": "0.1", "width_m": "4", "height_m": "4"}, "dimension_out_of_range"),
        ({"length_m": "x", "width_m": "4", "height_m": "4"}, "dimension_invalid"),
        (
            {"length_m": "4", "width_m": "4", "height_m": "4", "boarded": 9},
            "boarded_lifts_exceed_lifts",
        ),
        (
            {"length_m": "4", "width_m": "4", "height_m": "4", "load_class_name": "huge"},
            "load_class_invalid",
        ),
        (
            {
                "length_m": "4",
                "width_m": "4",
                "height_m": "4",
                "bay_length_m": "2.4",
                "load_class_name": "heavy",
            },
            "bay_length_exceeds_load_class",
        ),
    ],
)
def test_birdcage_invalid_input_fails_loudly(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        birdcage_takeoff(**kwargs)  # type: ignore[arg-type]
    assert excinfo.value.code == code
