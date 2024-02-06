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
