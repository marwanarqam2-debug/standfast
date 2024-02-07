"""Temporary roof and propping/shoring take-offs.

The two designs a yard prices when the building itself is the
problem: a temporary roof over an open span while the permanent
roof is off, and a grid of props carrying a slab or wall while
structure is cut away beneath it. Both are priced from stated
assumptions (sheet size, uplift pressure, prop capacity) that ride
in the result extras, because the assumptions are exactly what a
competent designer must replace with real numbers.

**Estimating aid only, not structural certification** -- see
:mod:`standfast.design`. Temporary roofs fail by wind uplift and
propping fails by overload and instability; neither failure mode
is checked by counting components.
"""

from __future__ import annotations

import math
from decimal import Decimal
from fractions import Fraction

from standfast.design import LOAD_CLASSES
from standfast.design_assembly import VariantTakeOff, assemble, couplers_for
from standfast.design_geometry import (
    DimensionInput,
    bounded,
    collect_warnings,
    whole_units,
)
from standfast.errors import ValidationError

#: Sheeting the estimator prices, as stocked.
SHEETING_TYPES = ("corrugated", "tarpaulin")
#: One corrugated sheet as stocked, metres (length x cover width).
SHEET_LENGTH_M = Decimal("3.0")
SHEET_COVER_WIDTH_M = Decimal("1.0")
#: Tarpaulin bay sheet as stocked, metres.
TARPAULIN_LENGTH_M = Decimal("6.0")
TARPAULIN_COVER_WIDTH_M = Decimal("4.0")
#: Stated uplift assumption for the warning arithmetic, kN/m2.
#: Deliberately round and labelled: real uplift depends on site
#: exposure, roof shape and openings, and is a design input.
UPLIFT_PRESSURE_KPA = Decimal("0.5")
_GRAVITY = Decimal("9.81")


def temporary_roof_takeoff(
    *,
    span_m: DimensionInput,
    length_m: DimensionInput,
    pitch_degrees: DimensionInput = "15",
    eaves_height_m: DimensionInput = "6",
    bay_length_m: DimensionInput = "2.0",
    sheeting: str = "corrugated",
) -> VariantTakeOff:
    """Take-off for a temporary roof over an open span.

    Frames stand at ``bay_length_m`` centres along ``length_m``;
    each frame is two standards at the eaves, a roof beam across
    the span and two rafters meeting at the ridge. Purlins run
    along the slope at roughly 1.5 m centres, sheeting covers the
    slope area in whole stocked sheets (laps are inside the cover
    width, waste is not priced), and diagonal bracing and ties
    are counted per frame. The uplift extra multiplies the plan
    area by a stated pressure assumption so the warning carries a
    number a designer can argue with.
    """
    span = bounded(span_m, field="span", minimum=Decimal("2"), maximum=Decimal("30"))
    length = bounded(length_m, field="length", minimum=Decimal("2"), maximum=Decimal("60"))
    pitch = bounded(pitch_degrees, field="pitch", minimum=Decimal("5"), maximum=Decimal("45"))
    eaves = bounded(
        eaves_height_m, field="eaves height", minimum=Decimal("2"), maximum=Decimal("30")
    )
    bay = bounded(bay_length_m, field="bay length", minimum=Decimal("1"), maximum=Decimal("3"))
    clean_sheeting = sheeting.strip().lower()
    if clean_sheeting not in SHEETING_TYPES:
        raise ValidationError(
            f"sheeting must be one of {', '.join(SHEETING_TYPES)}: {sheeting!r}",
            code="sheeting_invalid",
        )
    bays = whole_units(length, bay)
    frames = bays + 1
    half_span = float(span) / 2
    pitch_rad = math.radians(float(pitch))
    rafter_m = half_span / math.cos(pitch_rad)
    ridge_m = float(eaves) + half_span * math.tan(pitch_rad)
    slope_area = 2 * rafter_m * float(length)
    plan_area = float(span * length)
    if clean_sheeting == "corrugated":
        sheet_area = float(SHEET_LENGTH_M * SHEET_COVER_WIDTH_M)
    else:
        sheet_area = float(TARPAULIN_LENGTH_M * TARPAULIN_COVER_WIDTH_M)
    sheets = math.ceil(Decimal(str(slope_area)) / Decimal(str(sheet_area)))
    purlin_rows = whole_units(Decimal(str(rafter_m)), Decimal("1.5")) + 1
    counts: dict[str, int] = {
        "standards": 2 * frames,
        "roof_beams": frames,
        "rafters": 2 * frames,
        "purlins": 2 * purlin_rows * bays,
        "sheeting_sheets": sheets,
        "ledgers": 2 * bays,
        "transoms": 2 * frames,
        "diagonal_bracing": 2 * bays + 2,
        "ties": 2 * frames,
        "base_plates": 2 * frames,
        "sole_boards": 2 * frames,
    }
    counts.update(couplers_for(counts, standard_joints=0))
    uplift_kg = Decimal(str(plan_area)) * UPLIFT_PRESSURE_KPA * 1000 / _GRAVITY
    warnings = collect_warnings(
        "temporary roofs fail by wind uplift: at the stated "
        f"{UPLIFT_PRESSURE_KPA} kN/m2 assumption this roof sees roughly "
        f"{round(float(uplift_kg))} kg of uplift, which the ties and "
        "ballast/anchorage must resist -- a competent design must "
        "replace the assumption with site wind loading",
        (
            "pitch under 10 degrees; sheeting laps will pond and leak "
            "in driving rain, and snow load sits where it falls"
            if pitch < Decimal("10")
            else None
        ),
        (
            "span over 15 m; frame beams and rafter sizes are beyond a "
            "rule-of-thumb estimate and need bespoke design"
            if span > Decimal("15")
            else None
        ),
        (
            "tarpaulin sheeting flaps and tears at fixings in wind; "
            "price spare sheets and re-tensioning visits"
            if clean_sheeting == "tarpaulin"
            else None
        ),
    )
    return assemble(
        kind="temporary_roof",
        title="Temporary roof",
        inputs={
            "span_m": float(span),
            "length_m": float(length),
            "pitch_degrees": float(pitch),
            "eaves_height_m": float(eaves),
            "bay_length_m": float(bay),
            "sheeting": clean_sheeting,
            "load_class": "light",
            "load_kg_per_m2": LOAD_CLASSES["light"],
        },
        geometry={
            "bays": bays,
            "frames": frames,
            "ridge_height_m": round(ridge_m, 3),
            "rafter_length_m": round(rafter_m, 3),
            "purlin_rows_per_slope": purlin_rows,
        },
        counts=counts,
        tube_lengths_m={
            "standards": counts["standards"] * float(eaves),
            "roof_beams": frames * float(span),
            "rafters": counts["rafters"] * rafter_m,
            "purlins": counts["purlins"] * float(length) / bays,
            "ledgers": 2 * float(length),
            "transoms": counts["transoms"] * float(span) / 2,
            "diagonal_bracing": counts["diagonal_bracing"]
            * math.hypot(float(length) / bays, float(eaves)),
            "ties": float(counts["ties"]),
        },
        board_lengths_m={},
        platform_area_m2=plan_area,
        imposed_load_kg=plan_area * LOAD_CLASSES["light"],
        warnings=warnings,
        extras={
            "slope_area_m2": round(slope_area, 2),
            "sheet_area_m2": sheet_area,
            "uplift_pressure_kpa_assumed": float(UPLIFT_PRESSURE_KPA),
            "wind_uplift_kg_estimate": round(float(uplift_kg), 1),
            "maintenance_access_allowance_kg": round(plan_area * LOAD_CLASSES["light"], 1),
        },
    )


def propping_takeoff(
    *,
    length_m: DimensionInput,
    width_m: DimensionInput,
    height_m: DimensionInput,
    imposed_load_kg_per_m2: DimensionInput,
    prop_capacity_kg: DimensionInput = "2000",
    max_spacing_m: DimensionInput = "1.8",
) -> VariantTakeOff:
    """Take-off for a propping/shoring grid under a slab or wall.

    Props stand on a rectangular grid over ``length_m`` x
    ``width_m`` at no more than ``max_spacing_m`` centres. If that
    grid would load each prop past ``prop_capacity_kg`` the grid
    tightens -- one row or column at a time, always on the wider
    actual spacing -- until the exact load per prop fits. The
    load per prop is reported as an exact fraction of the total,
    never rounded down into compliance. Head plates, sole boards
    and base plates are one per prop; ledgers and transoms lace
    the grid at two levels and diagonal bracing ties the perimeter
    bays, because an unbraced prop grid is a mechanism.
    """
    length = bounded(length_m, field="length", minimum=Decimal("1"), maximum=Decimal("60"))
    width = bounded(width_m, field="width", minimum=Decimal("1"), maximum=Decimal("60"))
    height = bounded(height_m, field="height", minimum=Decimal("1"), maximum=Decimal("12"))
    load_per_m2 = bounded(
        imposed_load_kg_per_m2,
        field="imposed load",
        minimum=Decimal("1"),
        maximum=Decimal("20000"),
    )
    capacity = bounded(
        prop_capacity_kg, field="prop capacity", minimum=Decimal("100"), maximum=Decimal("20000")
    )
    spacing = bounded(
        max_spacing_m, field="max spacing", minimum=Decimal("0.5"), maximum=Decimal("3")
    )
    total_load = Fraction(length * width * load_per_m2)
    required_props = math.ceil(total_load / Fraction(capacity))
    columns = whole_units(length, spacing) + 1
    rows = whole_units(width, spacing) + 1
    while columns * rows < required_props:
        # Tighten the dimension whose actual spacing is wider; ties
        # go to columns so the result is deterministic.
        if length / (columns - 1) >= width / (rows - 1):
            columns += 1
        else:
            rows += 1
    props = columns * rows
    load_per_prop = total_load / props
    actual_spacing_length = length / (columns - 1)
    actual_spacing_width = width / (rows - 1)
    ledger_runs = 2 * rows * (columns - 1)
    transom_runs = 2 * columns * (rows - 1)
    perimeter_bays = 2 * ((columns - 1) + (rows - 1))
    counts: dict[str, int] = {
        "props": props,
        "head_plates": props,
        "base_plates": props,
        "sole_boards": props,
        "ledgers": ledger_runs,
        "transoms": transom_runs,
        "diagonal_bracing": perimeter_bays,
    }
    counts.update(couplers_for(counts, standard_joints=0))
    utilisation_bp = round(load_per_prop / Fraction(capacity) * 10000)
    warnings = collect_warnings(
        "propping carries structure: prop capacity, head/sole bearing, "
        "lacing and bracing, and the load path into the ground all need "
        "a competent design; this estimate only counts a grid that "
        "keeps the exact load per prop within the stated capacity",
        (
            "grid tightened past the maximum spacing to respect prop "
            "capacity; the imposed load, not the spacing rule, is "
            "driving this layout"
            if props > (whole_units(length, spacing) + 1) * (whole_units(width, spacing) + 1)
            else None
        ),
        (
            "props over 6 m tall; buckling capacity falls with height "
            "and the stated capacity must be the derated figure"
            if height > Decimal("6")
            else None
        ),
        (
            "props running above 90% of stated capacity; any load underestimate overloads them"
            if utilisation_bp > 9000
            else None
        ),
    )
    return assemble(
        kind="propping",
        title="Propping / shoring grid",
        inputs={
            "length_m": float(length),
            "width_m": float(width),
            "height_m": float(height),
            "imposed_load_kg_per_m2": float(load_per_m2),
            "prop_capacity_kg": float(capacity),
            "max_spacing_m": float(spacing),
        },
        geometry={
            "columns": columns,
            "rows": rows,
            "props": props,
            "actual_spacing_length_m": round(float(actual_spacing_length), 3),
            "actual_spacing_width_m": round(float(actual_spacing_width), 3),
        },
        counts=counts,
        tube_lengths_m={
            "props": props * float(height),
            "ledgers": ledger_runs * float(actual_spacing_length),
            "transoms": transom_runs * float(actual_spacing_width),
            "diagonal_bracing": perimeter_bays * math.hypot(float(spacing), float(height)),
        },
        board_lengths_m={},
        platform_area_m2=float(length * width),
        imposed_load_kg=float(total_load),
        warnings=warnings,
        extras={
            "total_load_kg": float(total_load),
            "required_props_by_capacity": required_props,
            "load_per_prop_kg": round(float(load_per_prop), 2),
            "load_per_prop_fraction": f"{load_per_prop.numerator}/{load_per_prop.denominator}",
            "prop_utilisation_bp": utilisation_bp,
        },
    )
