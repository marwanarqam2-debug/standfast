"""Birdcage, stair tower and loading bay take-offs.

These are the free-standing and access structures a yard quotes
alongside the independent tied facade scaffold: a birdcage (a grid of
standards boarded at the top, for ceiling and soffit work), a stair
tower (access between levels), and a loading bay (a gated platform
for landing materials). Each is a pure calculator over the shared
geometry helpers, returning the common variant take-off shape.

**Estimating aid only, not structural certification** -- see
:mod:`standfast.design`. Stability of a free-standing birdcage or
tower in particular depends on base dimensions, bracing and ties
that this estimator prices but does not verify.
"""

from __future__ import annotations

import math
from decimal import Decimal

from standfast.design import LOAD_CLASSES, MAX_BAY_LENGTH_M
from standfast.design_assembly import VariantTakeOff, assemble, couplers_for
from standfast.design_geometry import (
    DimensionInput,
    board_overhang_warning,
    boarded_lifts,
    boards_across,
    bounded,
    collect_warnings,
    height_warning,
    load_class,
    part_lift_warning,
    whole_units,
)
from standfast.errors import ValidationError


def _bay_and_lift(
    bay_length_m: DimensionInput, lift_height_m: DimensionInput, clean_load: str
) -> tuple[Decimal, Decimal]:
    bay = bounded(bay_length_m, field="bay length", minimum=Decimal("0.5"), maximum=Decimal("3.0"))
    lift = bounded(
        lift_height_m, field="lift height", minimum=Decimal("1.0"), maximum=Decimal("2.5")
    )
    max_bay = MAX_BAY_LENGTH_M[clean_load]
    if bay > max_bay:
        raise ValidationError(
            f"bay length {bay} m exceeds the {max_bay} m estimating limit for "
            f"{clean_load} loading; shorten the bays or lighten the load class",
            code="bay_length_exceeds_load_class",
        )
    return bay, lift


def birdcage_takeoff(
    *,
    length_m: DimensionInput,
    width_m: DimensionInput,
    height_m: DimensionInput,
    bay_length_m: DimensionInput = "2.0",
    lift_height_m: DimensionInput = "2.0",
    boarded: int | None = None,
    load_class_name: str = "light",
) -> VariantTakeOff:
    """Take-off for a birdcage: a standards grid boarded at the top.

    Standards stand at every grid intersection, one tube per lift.
    Ledgers run both ways at every lift plus a kicker. The boarded
    lifts (the top lift by default -- birdcages are usually boarded
    once, at working height) carry whole boards across the width,
    toe boards and two guardrails around the full perimeter, because
    unlike a facade scaffold there is no building face. Bracing is
    one diagonal per lift on each of the four faces per four bays.
    There are no ties: a birdcage stands on its own base, which is
    exactly why the warnings call out stability.
    """
    clean_load = load_class(load_class_name, LOAD_CLASSES)
    length = bounded(length_m, field="length", minimum=Decimal("0.5"), maximum=Decimal("200"))
    width = bounded(width_m, field="width", minimum=Decimal("0.5"), maximum=Decimal("200"))
    height = bounded(height_m, field="height", minimum=Decimal("0.5"), maximum=Decimal("60"))
    bay, lift = _bay_and_lift(bay_length_m, lift_height_m, clean_load)
    bays_x = whole_units(length, bay)
    bays_y = whole_units(width, bay)
    lifts = whole_units(height, lift)
    boarded_count = boarded_lifts(boarded, lifts=lifts, default=1)
    positions = (bays_x + 1) * (bays_y + 1)
    perimeter_bays = 2 * (bays_x + bays_y)
    counts: dict[str, int] = {
        "standards": positions * lifts,
        "ledgers": ((bays_y + 1) * bays_x + (bays_x + 1) * bays_y) * (lifts + 1),
        "transoms": positions * lifts,
        "boards": boarded_count * bays_x * boards_across(width),
        "toe_boards": boarded_count * perimeter_bays,
        "guardrails": boarded_count * 2 * perimeter_bays,
        "diagonal_bracing": lifts * 2 * (math.ceil(bays_x / 4) + math.ceil(bays_y / 4)),
        "ties": 0,
        "base_plates": positions,
        "sole_boards": positions,
    }
    counts.update(couplers_for(counts, standard_joints=positions * max(0, lifts - 1)))
    length_f, width_f, height_f, lift_f = float(length), float(width), float(height), float(lift)
    diagonal = counts["diagonal_bracing"] * math.hypot(float(bay), lift_f)
    warnings = collect_warnings(
        part_lift_warning(height, lift, lifts),
        board_overhang_warning(width),
        height_warning(height),
        "birdcage is free-standing with no ties priced; base stability, "
        "bracing and any tying to the structure need a competent design",
        (
            "height exceeds the smaller base dimension; a free-standing "
            "birdcage this tall needs tying or buttressing, not priced here"
            if height > min(length, width)
            else None
        ),
    )
    return assemble(
        kind="birdcage",
        title="Birdcage scaffold",
        inputs={
            "length_m": length_f,
            "width_m": width_f,
            "height_m": height_f,
            "bay_length_m": float(bay),
            "lift_height_m": lift_f,
            "boarded_lifts": boarded_count,
            "load_class": clean_load,
            "load_kg_per_m2": LOAD_CLASSES[clean_load],
        },
        geometry={
            "bays_length": bays_x,
            "bays_width": bays_y,
            "lifts": lifts,
            "boarded_lifts": boarded_count,
            "standard_positions": positions,
        },
        counts=counts,
        tube_lengths_m={
            "standards": positions * height_f,
            "ledgers": ((bays_y + 1) * length_f + (bays_x + 1) * width_f) * (lifts + 1),
            "transoms": positions * lifts * float(bay),
            "guardrails": boarded_count * 2 * 2 * (length_f + width_f),
            "diagonal_bracing": diagonal,
            "ties": 0.0,
        },
        board_lengths_m={
            "boards": counts["boards"] * (length_f / bays_x),
            "toe_boards": boarded_count * 2 * (length_f + width_f),
        },
        platform_area_m2=length_f * width_f,
        imposed_load_kg=length_f * width_f * LOAD_CLASSES[clean_load],
        warnings=warnings,
    )


#: Stair treads are priced at this rise; a 2 m lift is ten treads.
TREAD_RISE_M = Decimal("0.2")
#: A stair tower narrower than this cannot fit a flight and landing.
MIN_TOWER_WIDTH_M = Decimal("1.2")


def stair_tower_takeoff(
    *,
    height_m: DimensionInput,
    length_m: DimensionInput = "2.5",
    width_m: DimensionInput = "1.5",
    lift_height_m: DimensionInput = "2.0",
    flights_per_lift: int = 1,
) -> VariantTakeOff:
    """Take-off for a stair/access tower serving a scaffold.

    Four corner standards (plus intermediates on a long footprint)
    carry one flight per lift by default, switchback towers take two.
    Treads are priced at a 200 mm rise, landings are boarded at every
    lift, and guardrails run the full perimeter of every lift because
    a tower has no building face to lean on. Bracing is one diagonal
    per face per lift. The imposed load is light (access only): a
    stair tower is not a loading platform, and the warnings say so.
    """
    height = bounded(height_m, field="height", minimum=Decimal("0.5"), maximum=Decimal("60"))
    length = bounded(length_m, field="length", minimum=Decimal("1.5"), maximum=Decimal("6"))
    width = bounded(width_m, field="width", minimum=MIN_TOWER_WIDTH_M, maximum=Decimal("4"))
    lift = bounded(
        lift_height_m, field="lift height", minimum=Decimal("1.0"), maximum=Decimal("2.5")
    )
    if isinstance(flights_per_lift, bool) or flights_per_lift not in (1, 2):
        raise ValidationError(
            "flights per lift must be 1 (straight) or 2 (switchback)",
            code="flights_per_lift_invalid",
        )
    lifts = whole_units(height, lift)
    # Intermediate standards once the footprint outgrows one bay.
    positions = 4 + 2 * max(0, whole_units(length, Decimal("2.5")) - 1)
    perimeter_bays = 2 * (whole_units(length, Decimal("2.5")) + 1)
    treads_per_flight = whole_units(lift, TREAD_RISE_M)
    counts: dict[str, int] = {
        "standards": positions * lifts,
        "ledgers": perimeter_bays * (lifts + 1),
        "transoms": positions * lifts,
        "stair_treads": treads_per_flight * flights_per_lift * lifts,
        "landing_boards": lifts * boards_across(width),
        "toe_boards": lifts * perimeter_bays,
        "guardrails": lifts * 2 * perimeter_bays,
        "diagonal_bracing": lifts * 4,
        "ties": lifts,
        "base_plates": positions,
        "sole_boards": positions,
        "gates": 1,
    }
    counts.update(couplers_for(counts, standard_joints=positions * max(0, lifts - 1)))
    length_f, width_f, height_f, lift_f = float(length), float(width), float(height), float(lift)
    warnings = collect_warnings(
        part_lift_warning(height, lift, lifts),
        height_warning(height),
        "stair tower is priced for access (light) loading only; "
        "do not land materials on the flights or landings",
        "tower must be tied to the scaffold or building it serves; "
        "one tie per lift is priced, the pattern needs a competent design",
    )
    return assemble(
        kind="stair_tower",
        title="Stair / access tower",
        inputs={
            "height_m": height_f,
            "length_m": length_f,
            "width_m": width_f,
            "lift_height_m": lift_f,
            "flights_per_lift": flights_per_lift,
            "load_class": "light",
            "load_kg_per_m2": LOAD_CLASSES["light"],
        },
        geometry={
            "lifts": lifts,
            "standard_positions": positions,
            "treads_per_flight": treads_per_flight,
            "flights": flights_per_lift * lifts,
        },
        counts=counts,
        tube_lengths_m={
            "standards": positions * height_f,
            "ledgers": 2 * (length_f + width_f) * (lifts + 1),
            "transoms": positions * lifts * width_f,
            "guardrails": lifts * 2 * 2 * (length_f + width_f),
            "diagonal_bracing": counts["diagonal_bracing"] * math.hypot(length_f, lift_f),
            "ties": float(counts["ties"]),
        },
        board_lengths_m={
            "landing_boards": counts["landing_boards"] * length_f,
            "toe_boards": lifts * 2 * (length_f + width_f),
        },
        platform_area_m2=length_f * width_f,
        imposed_load_kg=length_f * width_f * LOAD_CLASSES["light"],
        warnings=warnings,
    )


def loading_bay_takeoff(
    *,
    width_m: DimensionInput,
    depth_m: DimensionInput,
    height_m: DimensionInput,
    lift_height_m: DimensionInput = "2.0",
    load_class_name: str = "heavy",
    gates: int = 1,
) -> VariantTakeOff:
    """Take-off for a loading bay: a gated platform for landing materials.

    The platform is boarded at the top lift only, double-boarded
    (two layers) because pallet loads land on it, with toe boards
    and guardrails on the three exposed sides and a gate closing
    the fourth. Standards are doubled at the corners -- the load
    path for a landed pallet is not the place for a single tube --
    and ties back to the building or parent scaffold are priced at
    two per lift. Heavy loading is the default and the imposed load
    is stated for the whole platform.
    """
    clean_load = load_class(load_class_name, LOAD_CLASSES)
    width = bounded(width_m, field="width", minimum=Decimal("1.0"), maximum=Decimal("10"))
    depth = bounded(depth_m, field="depth", minimum=Decimal("1.0"), maximum=Decimal("6"))
    height = bounded(height_m, field="height", minimum=Decimal("0.5"), maximum=Decimal("60"))
    lift = bounded(
        lift_height_m, field="lift height", minimum=Decimal("1.0"), maximum=Decimal("2.5")
    )
    if isinstance(gates, bool) or not isinstance(gates, int) or gates < 1 or gates > 4:
        raise ValidationError("gates must be between 1 and 4", code="gates_invalid")
    lifts = whole_units(height, lift)
    bays_w = whole_units(width, Decimal("2.0"))
    bays_d = whole_units(depth, Decimal("2.0"))
    # Corner standards doubled: 4 extra positions over the grid.
    positions = (bays_w + 1) * (bays_d + 1) + 4
    exposed_bays = 2 * bays_d + bays_w
    counts: dict[str, int] = {
        "standards": positions * lifts,
        "ledgers": ((bays_d + 1) * bays_w + (bays_w + 1) * bays_d) * (lifts + 1),
        "transoms": positions * lifts,
        # Double-boarded platform: two layers of whole boards.
        "boards": 2 * bays_w * boards_across(depth),
        "toe_boards": exposed_bays,
        "guardrails": 2 * exposed_bays,
        "diagonal_bracing": lifts * 4,
        "ties": 2 * lifts,
        "base_plates": positions,
        "sole_boards": positions,
        "gates": gates,
    }
    counts.update(couplers_for(counts, standard_joints=positions * max(0, lifts - 1)))
    width_f, depth_f, height_f, lift_f = float(width), float(depth), float(height), float(lift)
    warnings = collect_warnings(
        part_lift_warning(height, lift, lifts),
        board_overhang_warning(depth),
        height_warning(height),
        "loading bay platform is double-boarded and corner standards are "
        "doubled in this estimate; the landed load, gate operation and "
        "tie pattern need a competent design",
        (
            "light loading on a loading bay is unusual; check the landed "
            "pallet weight against the platform area before quoting"
            if clean_load == "light"
            else None
        ),
    )
    return assemble(
        kind="loading_bay",
        title="Loading bay",
        inputs={
            "width_m": width_f,
            "depth_m": depth_f,
            "height_m": height_f,
            "lift_height_m": lift_f,
            "load_class": clean_load,
            "load_kg_per_m2": LOAD_CLASSES[clean_load],
            "gates": gates,
        },
        geometry={
            "bays_width": bays_w,
            "bays_depth": bays_d,
            "lifts": lifts,
            "standard_positions": positions,
            "boarded_lifts": 1,
        },
        counts=counts,
        tube_lengths_m={
            "standards": positions * height_f,
            "ledgers": ((bays_d + 1) * width_f + (bays_w + 1) * depth_f) * (lifts + 1),
            "transoms": positions * lifts * depth_f,
            "guardrails": 2 * (2 * depth_f + width_f),
            "diagonal_bracing": counts["diagonal_bracing"] * math.hypot(depth_f, lift_f),
            "ties": float(counts["ties"]),
        },
        board_lengths_m={
            "boards": counts["boards"] * (width_f / bays_w),
            "toe_boards": 2 * depth_f + width_f,
        },
        platform_area_m2=width_f * depth_f,
        imposed_load_kg=width_f * depth_f * LOAD_CLASSES[clean_load],
        warnings=warnings,
        extras={"double_boarded": True, "corner_standards_doubled": True},
    )
