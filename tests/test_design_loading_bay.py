"""Loading bay take-off: double boarding, doubled corners, gates."""

from __future__ import annotations

import json

import pytest

from standfast.design_structures import loading_bay_takeoff
from standfast.errors import ValidationError


def test_loading_bay_exact_case() -> None:
    # 4 m wide x 2 m deep, 6 m high: 2 x 1 bays, grid 3x2=6 positions
    # plus 4 doubled corners = 10, 3 lifts.
    result = loading_bay_takeoff(width_m="4", depth_m="2", height_m="6")
    assert result.kind == "loading_bay"
    assert result.geometry["standard_positions"] == 10
    assert result.quantity("standards") == 30
    # Double boards: 2 layers x 2 bays x ceil(2/0.225)=9 across.
    assert result.quantity("boards") == 36
    assert result.quantity("gates") == 1
    assert result.quantity("ties") == 6
    assert result.imposed_load_kg == 8 * 300
    assert result.extras["double_boarded"] is True
    json.dumps(result.as_dict())


def test_loading_bay_light_load_warns() -> None:
    result = loading_bay_takeoff(
        width_m="2", depth_m="2", height_m="2", load_class_name="light", gates=2
    )
    assert result.quantity("gates") == 2
    assert any("light loading" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"width_m": "4", "depth_m": "2", "height_m": "6", "gates": 0}, "gates_invalid"),
        ({"width_m": "40", "depth_m": "2", "height_m": "6"}, "dimension_out_of_range"),
    ],
)
def test_loading_bay_invalid_input(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        loading_bay_takeoff(**kwargs)  # type: ignore[arg-type]
    assert excinfo.value.code == code
