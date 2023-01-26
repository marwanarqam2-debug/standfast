"""Cantilever take-off: ballast from the overturning moment, exact."""

from __future__ import annotations

import json

import pytest

from standfast.design_special import cantilever_takeoff
from standfast.errors import ValidationError


def test_cantilever_ballast_arithmetic() -> None:
    # 2 m projection x 4 m wide, medium 200 kg/m2: imposed 1600 kg,
    # self-weight allowance 25 kg/m2 x 8 m2 = 200 kg, moment at half
    # projection: 1800 x 1 = 1800 kgm. Ballast at 3 m back span with
    # FoS 2: 1800 x 2 / 3 = 1200 kg = 48 blocks of 25 kg.
    result = cantilever_takeoff(projection_m="2", width_m="4", back_span_m="3")
    assert result.kind == "cantilever"
    assert result.extras["overturning_moment_kgm"] == 1800.0
    assert result.extras["required_ballast_kg"] == 1200.0
    assert result.quantity("ballast_blocks") == 48
    assert result.extras["ballast_provided_kg"] == 1200
    # Needles at 2 m spacing over 4 m: 3 needles, 2 bays.
    assert result.quantity("needles") == 3
    assert result.quantity("anchors") == 6
    assert result.imposed_load_kg == 1600.0
    json.dumps(result.as_dict())


def test_cantilever_ballast_rounds_up_to_whole_blocks() -> None:
    result = cantilever_takeoff(projection_m="1.5", width_m="3", back_span_m="2.5")
    assert result.extras["ballast_provided_kg"] >= result.extras["required_ballast_kg"]
    assert result.quantity("ballast_blocks") * 25 == result.extras["ballast_provided_kg"]


def test_cantilever_projection_beyond_back_span_warns() -> None:
    result = cantilever_takeoff(projection_m="3", width_m="2", back_span_m="2")
    assert any("exceeds the back span" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"projection_m": "3.5", "width_m": "4"}, "dimension_out_of_range"),
        ({"projection_m": "2", "width_m": "4", "needles": 1}, "needles_invalid"),
    ],
)
def test_cantilever_invalid_input(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        cantilever_takeoff(**kwargs)  # type: ignore[arg-type]
    assert excinfo.value.code == code
