"""Cantilever and chimney-saddle take-offs.

The two designs where the structure cannot simply stand on the
ground: a cantilever platform projecting from a building on needle
beams held down by ballast, and a chimney saddle -- a boarded
platform built around a chimney stack on a pitched roof. The
cantilever prices its counterweight from the overturning moment
with a stated factor of safety, because "some blocks" is not an
estimate a yard can quote or a crew can build to.

**Estimating aid only, not structural certification** -- see
:mod:`standfast.design`. Cantilever and roof work are exactly where
a bespoke design by a competent person is required before erection.
"""

from __future__ import annotations

import math
from decimal import Decimal

from standfast.design import LOAD_CLASSES
from standfast.design_assembly import VariantTakeOff, assemble, couplers_for
from standfast.design_geometry import (
    DimensionInput,
    board_overhang_warning,
    boards_across,
    bounded,
    collect_warnings,
    load_class,
    whole_units,
)
from standfast.errors import ValidationError

#: Counterweight must resist the overturning moment by this factor.
BALLAST_SAFETY_FACTOR = Decimal("2")
#: One kentledge/ballast block as stocked.
BALLAST_BLOCK_KG = 25
#: Longest projection this estimator will price; beyond it, bespoke.
MAX_PROJECTION_M = Decimal("3.0")


def cantilever_takeoff(
    *,
    projection_m: DimensionInput,
    width_m: DimensionInput,
    back_span_m: DimensionInput = "3.0",
    load_class_name: str = "medium",
    needles: int | None = None,
) -> VariantTakeOff:
    """Take-off for a cantilever platform on needle beams and ballast.

    The platform projects ``projection_m`` from the building face and
    is ``width_m`` wide. Needle beams at nominal 2 m spacing carry it
    back over ``back_span_m`` inside the building, where ballast
    holds them down. The overturning moment is the imposed load plus
    an allowance for the platform's own weight, both acting at half
    the projection; the required ballast resists it at the back span
    with a factor of safety of two, rounded up to whole 25 kg
    blocks. Anchors (two per needle) are priced as well as ballast,
    because in practice both are used and the crew needs them on the
    wagon either way.
    """
    clean_load = load_class(load_class_name, LOAD_CLASSES)
    projection = bounded(
        projection_m, field="projection", minimum=Decimal("0.5"), maximum=MAX_PROJECTION_M
    )
    width = bounded(width_m, field="width", minimum=Decimal("0.6"), maximum=Decimal("30"))
    back_span = bounded(
        back_span_m, field="back span", minimum=Decimal("1.0"), maximum=Decimal("10")
    )
    if needles is not None and (
        isinstance(needles, bool) or not isinstance(needles, int) or needles < 2
    ):
        raise ValidationError(
            "needles must be a whole number of at least 2", code="needles_invalid"
        )
    needle_count = needles if needles is not None else whole_units(width, Decimal("2.0")) + 1
    bays = needle_count - 1
    area = projection * width
    imposed_kg = area * LOAD_CLASSES[clean_load]
    # Platform self-weight allowance: boards, tubes and fittings at
    # roughly 25 kg per square metre of platform, stated openly.
    self_weight_kg = area * Decimal("25")
    overturning_kgm = (imposed_kg + self_weight_kg) * projection / 2
    required_ballast_kg = overturning_kgm * BALLAST_SAFETY_FACTOR / back_span
    ballast_blocks = math.ceil(required_ballast_kg / BALLAST_BLOCK_KG)
    counts: dict[str, int] = {
        "needles": needle_count,
        "ledgers": 3 * bays,
        "transoms": needle_count * 2,
        "boards": bays * boards_across(projection),
        "toe_boards": bays + 2,
        "guardrails": 2 * (bays + 2),
        "diagonal_bracing": 2,
        "ties": needle_count,
        "anchors": 2 * needle_count,
        "ballast_blocks": ballast_blocks,
        "base_plates": needle_count,
        "sole_boards": needle_count,
    }
    counts.update(couplers_for(counts, standard_joints=0))
    projection_f, width_f = float(projection), float(width)
    warnings = collect_warnings(
        board_overhang_warning(projection),
        "cantilever ballast is priced from the overturning moment with a "
        "factor of safety of 2 on the back span; needle bearing, anchor "
        "pull-out and the building structure need a competent design",
        (
            "projection exceeds the back span; ballast grows quickly and "
            "anchoring into the structure is usually the real answer"
            if projection > back_span
            else None
        ),
    )
    return assemble(
        kind="cantilever",
        title="Cantilever platform",
        inputs={
            "projection_m": projection_f,
            "width_m": width_f,
            "back_span_m": float(back_span),
            "load_class": clean_load,
            "load_kg_per_m2": LOAD_CLASSES[clean_load],
            "needles": needle_count,
        },
        geometry={"bays": bays, "needles": needle_count},
        counts=counts,
        tube_lengths_m={
            "ledgers": 3 * width_f,
            "transoms": needle_count * 2 * projection_f,
            "guardrails": 2 * (width_f + 2 * projection_f),
            "diagonal_bracing": 2 * math.hypot(projection_f, 2.0),
            "ties": float(needle_count),
        },
        board_lengths_m={
            "boards": counts["boards"] * (width_f / bays),
            "toe_boards": width_f + 2 * projection_f,
        },
        platform_area_m2=float(area),
        imposed_load_kg=float(imposed_kg),
        warnings=warnings,
        extras={
            "overturning_moment_kgm": round(float(overturning_kgm), 1),
            "required_ballast_kg": round(float(required_ballast_kg), 1),
            "ballast_provided_kg": ballast_blocks * BALLAST_BLOCK_KG,
            "ballast_safety_factor": float(BALLAST_SAFETY_FACTOR),
            "platform_self_weight_allowance_kg": round(float(self_weight_kg), 1),
        },
    )


def chimney_saddle_takeoff(
    *,
    chimney_width_m: DimensionInput,
    chimney_depth_m: DimensionInput,
    platform_width_m: DimensionInput = "0.9",
    roof_pitch_degrees: DimensionInput = "35",
    height_above_roof_m: DimensionInput = "1.5",
) -> VariantTakeOff:
    """Take-off for a chimney saddle: a platform built around a stack.

    The platform rings the chimney at ``platform_width_m`` on all
    four sides, boarded once, with toe boards and guardrails around
    the outer perimeter and ties into the stack. Standards are
    priced at the platform corners and midpoints, sole boards spread
    the load on the roof, and a ladder is included for access from
    the eaves. Roof pitch is validated and reported: past 45 degrees
    the warnings say plainly that this stops being a rule-of-thumb
    job.
    """
    chimney_w = bounded(
        chimney_width_m, field="chimney width", minimum=Decimal("0.3"), maximum=Decimal("5")
    )
    chimney_d = bounded(
        chimney_depth_m, field="chimney depth", minimum=Decimal("0.3"), maximum=Decimal("5")
    )
    platform = bounded(
        platform_width_m, field="platform width", minimum=Decimal("0.6"), maximum=Decimal("2.0")
    )
    pitch = bounded(
        roof_pitch_degrees, field="roof pitch", minimum=Decimal("0"), maximum=Decimal("70")
    )
    stack_height = bounded(
        height_above_roof_m,
        field="height above roof",
        minimum=Decimal("0.3"),
        maximum=Decimal("6"),
    )
    outer_w = chimney_w + 2 * platform
    outer_d = chimney_d + 2 * platform
    bays_w = whole_units(outer_w, Decimal("2.0"))
    bays_d = whole_units(outer_d, Decimal("2.0"))
    positions = 2 * (bays_w + bays_d)
    perimeter_bays = 2 * (bays_w + bays_d)
    platform_area = outer_w * outer_d - chimney_w * chimney_d
    counts: dict[str, int] = {
        "standards": positions,
        "ledgers": 2 * perimeter_bays,
        "transoms": positions,
        "boards": bays_w * boards_across(platform) * 2 + bays_d * boards_across(platform) * 2,
        "toe_boards": perimeter_bays,
        "guardrails": 2 * perimeter_bays,
        "diagonal_bracing": 4,
        "ties": 4,
        "base_plates": positions,
        "sole_boards": positions * 2,
        "ladders": 1,
    }
    counts.update(couplers_for(counts, standard_joints=0))
    outer_w_f, outer_d_f = float(outer_w), float(outer_d)
    warnings = collect_warnings(
        "chimney saddle bears on the roof structure through sole boards; "
        "rafter bearing, stack tie integrity and flashing protection "
        "need checking on site before erection",
        (
            "roof pitch over 45 degrees; this is beyond a rule-of-thumb "
            "estimate and needs a bespoke design"
            if pitch > Decimal("45")
            else None
        ),
        (
            "stack rises well above the platform; guardrail height and "
            "access to the top of the stack need planning"
            if stack_height > Decimal("2.5")
            else None
        ),
    )
    return assemble(
        kind="chimney_saddle",
        title="Chimney saddle",
        inputs={
            "chimney_width_m": float(chimney_w),
            "chimney_depth_m": float(chimney_d),
            "platform_width_m": float(platform),
            "roof_pitch_degrees": float(pitch),
            "height_above_roof_m": float(stack_height),
            "load_class": "light",
            "load_kg_per_m2": LOAD_CLASSES["light"],
        },
        geometry={
            "outer_width_m": round(outer_w_f, 3),
            "outer_depth_m": round(outer_d_f, 3),
            "standard_positions": positions,
        },
        counts=counts,
        tube_lengths_m={
            "standards": positions * float(stack_height),
            "ledgers": 2 * 2 * (outer_w_f + outer_d_f),
            "transoms": positions * float(platform),
            "guardrails": 2 * 2 * (outer_w_f + outer_d_f),
            "diagonal_bracing": 4 * math.hypot(float(platform), float(stack_height)),
            "ties": 4.0,
        },
        board_lengths_m={
            "boards": counts["boards"] * float(platform),
            "toe_boards": 2 * (outer_w_f + outer_d_f),
        },
        platform_area_m2=float(platform_area),
        imposed_load_kg=float(platform_area * LOAD_CLASSES["light"]),
        warnings=warnings,
    )
