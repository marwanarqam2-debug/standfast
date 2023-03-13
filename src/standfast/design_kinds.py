"""Design kind registry: compute any take-off from a spec mapping.

Persistence and the CLI both need "given a kind and its inputs,
produce the take-off" without knowing each calculator's signature.
This module is that closed dispatch: unknown kinds and unknown spec
fields are refused loudly, missing required fields are named, and
the facade kind is adapted into the same result shape as the
variants so saved designs compare like with like.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from standfast.design import make_spec
from standfast.design_assembly import VariantTakeOff
from standfast.design_special import cantilever_takeoff, chimney_saddle_takeoff
from standfast.design_structures import (
    birdcage_takeoff,
    loading_bay_takeoff,
    stair_tower_takeoff,
)
from standfast.errors import ValidationError
from standfast.takeoff import takeoff

#: kind -> (title, required spec fields, optional spec fields)
DESIGN_KINDS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "facade": (
        "Independent tied facade scaffold",
        ("facade_length_m", "height_m"),
        ("bay_length_m", "lift_height_m", "width_m", "boarded_lifts", "load_class", "tie_pattern"),
    ),
    "birdcage": (
        "Birdcage scaffold",
        ("length_m", "width_m", "height_m"),
        ("bay_length_m", "lift_height_m", "boarded", "load_class_name"),
    ),
    "stair_tower": (
        "Stair / access tower",
        ("height_m",),
        ("length_m", "width_m", "lift_height_m", "flights_per_lift"),
    ),
    "loading_bay": (
        "Loading bay",
        ("width_m", "depth_m", "height_m"),
        ("lift_height_m", "load_class_name", "gates"),
    ),
    "cantilever": (
        "Cantilever platform",
        ("projection_m", "width_m"),
        ("back_span_m", "load_class_name", "needles"),
    ),
    "chimney_saddle": (
        "Chimney saddle",
        ("chimney_width_m", "chimney_depth_m"),
        ("platform_width_m", "roof_pitch_degrees", "height_above_roof_m"),
    ),
}

_CALCULATORS: dict[str, Callable[..., VariantTakeOff]] = {
    "birdcage": birdcage_takeoff,
    "stair_tower": stair_tower_takeoff,
    "loading_bay": loading_bay_takeoff,
    "cantilever": cantilever_takeoff,
    "chimney_saddle": chimney_saddle_takeoff,
}


def _facade_takeoff(spec: dict[str, Any]) -> VariantTakeOff:
    result = takeoff(make_spec(**spec))
    payload = result.as_dict()
    return VariantTakeOff(
        kind="facade",
        title=DESIGN_KINDS["facade"][0],
        inputs={
            key: payload[key]
            for key in (
                "facade_length_m",
                "height_m",
                "bay_length_m",
                "lift_height_m",
                "width_m",
                "load_class",
                "load_kg_per_m2",
                "tie_pattern",
            )
        },
        geometry={
            key: payload[key]
            for key in ("bays", "lifts", "boarded_lifts", "actual_bay_length_m", "boards_across")
        },
        items=result.items,
        total_components=result.total_components,
        total_weight_kg=result.total_weight_kg,
        erection_crew_hours=result.erection_crew_hours,
        dismantle_crew_hours=result.dismantle_crew_hours,
        platform_area_m2=result.platform_area_m2,
        imposed_load_kg=result.imposed_load_kg_per_boarded_lift,
        warnings=result.warnings,
    )


def compute_design(kind: str, spec: dict[str, Any]) -> VariantTakeOff:
    """Compute a take-off by kind, refusing unknown kinds/fields."""
    clean = kind.strip().lower()
    if clean not in DESIGN_KINDS:
        raise ValidationError(
            f"design kind must be one of {', '.join(DESIGN_KINDS)}: {kind!r}",
            code="design_kind_invalid",
        )
    _, required, optional = DESIGN_KINDS[clean]
    unknown = sorted(set(spec) - set(required) - set(optional))
    if unknown:
        raise ValidationError(
            f"unknown {clean} design field(s): {', '.join(unknown)}",
            code="design_field_unknown",
        )
    missing = [field for field in required if spec.get(field) is None]
    if missing:
        raise ValidationError(
            f"{clean} design needs: {', '.join(missing)}", code="design_field_missing"
        )
    if clean == "facade":
        return _facade_takeoff(spec)
    return _CALCULATORS[clean](**spec)


def design_kinds() -> list[dict[str, object]]:
    """The catalogue of design kinds and their spec fields."""
    return [
        {
            "kind": kind,
            "title": title,
            "required_fields": list(required),
            "optional_fields": list(optional),
        }
        for kind, (title, required, optional) in DESIGN_KINDS.items()
    ]
