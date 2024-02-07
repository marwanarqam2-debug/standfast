"""Design kind registry: closed dispatch, named missing fields."""

from __future__ import annotations

import pytest

from standfast.design_kinds import compute_design, design_kinds
from standfast.errors import ValidationError


def test_every_kind_computes_from_a_spec() -> None:
    specs = {
        "facade": {"facade_length_m": "10", "height_m": "6"},
        "birdcage": {"length_m": "6", "width_m": "4", "height_m": "6"},
        "stair_tower": {"height_m": "6"},
        "loading_bay": {"width_m": "4", "depth_m": "2", "height_m": "6"},
        "cantilever": {"projection_m": "2", "width_m": "4"},
        "chimney_saddle": {"chimney_width_m": "1", "chimney_depth_m": "1"},
        "temporary_roof": {"span_m": "10", "length_m": "20"},
        "propping": {
            "length_m": "10",
            "width_m": "6",
            "height_m": "3",
            "imposed_load_kg_per_m2": "500",
        },
    }
    for kind, spec in specs.items():
        result = compute_design(kind, spec)
        assert result.kind == kind
        assert result.total_components > 0
        assert result.as_dict()["disclaimer"]
    assert [row["kind"] for row in design_kinds()] == list(specs)


def test_facade_adapts_to_variant_shape() -> None:
    result = compute_design("facade", {"facade_length_m": "10", "height_m": "6"})
    assert result.geometry["bays"] == 5
    assert result.quantity("standards") == 36
    assert result.imposed_load_kg > 0


@pytest.mark.parametrize(
    ("kind", "spec", "code"),
    [
        ("tower", {"height_m": "6"}, "design_kind_invalid"),
        ("birdcage", {"length_m": "6"}, "design_field_missing"),
        (
            "birdcage",
            {"length_m": "6", "width_m": "4", "height_m": "6", "colour": "red"},
            "design_field_unknown",
        ),
    ],
)
def test_registry_refuses_bad_input(kind: str, spec: dict, code: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        compute_design(kind, spec)
    assert excinfo.value.code == code
