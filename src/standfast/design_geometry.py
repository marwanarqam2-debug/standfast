"""Shared geometry and dimension parsing for every scaffold design kind.

The facade take-off, birdcage, stair tower, loading bay, cantilever and
chimney saddle all parse metre dimensions the same way (exact
:class:`~decimal.Decimal`, never clamped), round bays and lifts up to
whole numbers, and board platforms with whole 225 mm boards. Those
rules live here once; each design kind states only its own layout
formulas on top of them.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation

from standfast.errors import ValidationError

DimensionInput = Decimal | int | float | str

#: A standard scaffold board is 225 mm wide; platforms are boarded with
#: whole boards, so the boarded width may overhang slightly.
BOARD_WIDTH_M = Decimal("0.225")


def dimension(value: DimensionInput, *, field: str) -> Decimal:
    """Parse a dimension in metres exactly, refusing nonsense loudly."""
    if isinstance(value, bool):
        raise ValidationError(f"{field} must be a length in metres", code="dimension_invalid")
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(
            f"{field} must be a length in metres: {value!r}", code="dimension_invalid"
        ) from None
    if not parsed.is_finite():
        raise ValidationError(f"{field} must be finite: {value!r}", code="dimension_invalid")
    return parsed


def bounded(value: DimensionInput, *, field: str, minimum: Decimal, maximum: Decimal) -> Decimal:
    """Parse a dimension and refuse it outside the estimating range.

    Bounds exist so a typo (a 600 m facade, a 20 m lift) fails at the
    terminal instead of producing a confident, wrong quote. Nothing is
    clamped into range.
    """
    parsed = dimension(value, field=field)
    if parsed < minimum or parsed > maximum:
        raise ValidationError(
            f"{field} must be between {minimum} m and {maximum} m: {parsed} m",
            code="dimension_out_of_range",
        )
    return parsed


def whole_units(span_m: Decimal, unit_m: Decimal) -> int:
    """Whole bays/lifts to cover ``span_m`` in ``unit_m`` steps, rounding up.

    Decimal division keeps an exact fit exact: 10 m in 2 m bays is five
    bays, never five plus a floating-point sliver.
    """
    return math.ceil(span_m / unit_m)


def boards_across(width_m: Decimal) -> int:
    """Whole 225 mm boards to cover a platform width, rounding up."""
    return whole_units(width_m, BOARD_WIDTH_M)


def positive_count(value: int | None, *, field: str) -> int | None:
    """Validate an optional positive whole-number count (lifts, flights)."""
    if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
        raise ValidationError(
            f"{field} must be a positive whole number", code="boarded_lifts_invalid"
        )
    return value


def boarded_lifts(requested: int | None, *, lifts: int, default: int | None = None) -> int:
    """Validate a boarded-lift count against the lifts that exist."""
    positive_count(requested, field="boarded lifts")
    boarded = requested if requested is not None else (default if default is not None else lifts)
    if boarded > lifts:
        raise ValidationError(
            f"boarded lifts ({boarded}) cannot exceed lifts ({lifts})",
            code="boarded_lifts_exceed_lifts",
        )
    return boarded


def load_class(value: str, classes: dict[str, int]) -> str:
    """Normalise and validate a load-class name against the known set."""
    clean = value.strip().lower()
    if clean not in classes:
        raise ValidationError(
            f"load class must be one of {', '.join(classes)}: {value!r}",
            code="load_class_invalid",
        )
    return clean


def part_lift_warning(height_m: Decimal, lift_height_m: Decimal, lifts: int) -> str | None:
    """Warn when the top lift is part height; tubes are counted per lift."""
    top = height_m - (lifts - 1) * lift_height_m
    if top < lift_height_m:
        return (
            f"top lift is part height ({float(top):.3f} m of {lift_height_m} m); "
            "standard tubes are still counted per lift"
        )
    return None


def board_overhang_warning(width_m: Decimal) -> str | None:
    """Warn when whole boards overhang the nominal platform width."""
    across = boards_across(width_m)
    covered = across * BOARD_WIDTH_M
    if covered > width_m:
        return (
            f"{across} whole boards cover {covered} m across a {width_m} m "
            "platform; expect board overhang or narrower boards"
        )
    return None


def height_warning(height_m: Decimal, *, threshold_m: Decimal = Decimal("20")) -> str | None:
    """Warn past the height where a rule of thumb stops being quotable."""
    if height_m > threshold_m:
        return (
            f"scaffold is over {threshold_m} m high; stability, wind loading and "
            "foundation checks need a bespoke design, not this estimate"
        )
    return None


def collect_warnings(*candidates: str | None) -> tuple[str, ...]:
    """Drop the warnings that do not apply, keeping order."""
    return tuple(warning for warning in candidates if warning is not None)
