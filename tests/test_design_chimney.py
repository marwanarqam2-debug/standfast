"""Chimney saddle take-off: platform ring, pitch warnings."""

from __future__ import annotations

import json

import pytest

from standfast.design_special import chimney_saddle_takeoff
from standfast.errors import ValidationError


def test_chimney_saddle_exact_case() -> None:
    # 1x1 m stack, 0.9 m platform: outer 2.8x2.8 m, platform area
    # 7.84 - 1 = 6.84 m2 at light 75 kg/m2.
    result = chimney_saddle_takeoff(chimney_width_m="1", chimney_depth_m="1")
    assert result.kind == "chimney_saddle"
    assert result.geometry["outer_width_m"] == 2.8
    assert result.platform_area_m2 == 6.84
    assert result.imposed_load_kg == 513.0
    assert result.quantity("ladders") == 1
    assert result.quantity("ties") == 4
    assert result.quantity("sole_boards") == 2 * result.quantity("base_plates")
    json.dumps(result.as_dict())


def test_chimney_saddle_steep_roof_warns() -> None:
    result = chimney_saddle_takeoff(
        chimney_width_m="1", chimney_depth_m="1", roof_pitch_degrees="50"
    )
    assert any("45 degrees" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"chimney_width_m": "0.1", "chimney_depth_m": "1"}, "dimension_out_of_range"),
        (
            {"chimney_width_m": "1", "chimney_depth_m": "1", "roof_pitch_degrees": "80"},
            "dimension_out_of_range",
        ),
    ],
)
def test_chimney_saddle_invalid_input(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        chimney_saddle_takeoff(**kwargs)  # type: ignore[arg-type]
    assert excinfo.value.code == code
