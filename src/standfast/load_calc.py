"""Design load checks: leg bearing, spreader sizing, ties, wind.

**Estimating aid only -- not structural certification.** The
formulas are transparent rules of thumb with stated assumptions:

* leg load is total load shared evenly over the legs (no
  eccentricity, no dynamic factor);
* ground bearing is compared as pressure under a square
  spreader, sized up to the next 50 mm;
* tie allowable loads per duty class are estimating assumptions
  (light 3.5 kN, medium 6.25 kN, heavy 12.5 kN per tie), not
  values from any standard;
* wind pressure uses the simplified 0.613 * v^2 relation with a
  stated solidity, no gust, terrain or shape factors.

A competent scaffold design to the applicable standard (for
example TG20 or a bespoke design by a qualified engineer) is
still required. Every result carries that disclaimer.
Arithmetic is exact Decimal; invalid input fails loudly.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal, InvalidOperation
from fractions import Fraction

from standfast.design import DISCLAIMER
from standfast.errors import ValidationError
from standfast.money import round_half_up
from standfast.store import Row

GRAVITY_MS2 = Decimal("9.80665")
WIND_COEFFICIENT = Decimal("0.613")
SPREADER_STEP_MM = 50
TIE_DUTY_CLASSES = ("light", "medium", "heavy")
TIE_ALLOWABLE_KN: dict[str, Decimal] = {
    "light": Decimal("3.5"),
    "medium": Decimal("6.25"),
    "heavy": Decimal("12.5"),
}
ASSUMPTIONS = (
    "even leg load sharing; square spreader sized to 50 mm steps; "
    "tie allowables are estimating assumptions (light 3.5 kN, "
    "medium 6.25 kN, heavy 12.5 kN per tie); wind pressure "
    "0.613 * v^2 with stated solidity, no gust/terrain/shape factors"
)


def _decimal(value: str | int | Decimal, *, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValidationError(
            f"{field} must be a number, got {value!r}", code="load_check_input_invalid"
        ) from None
    if not result.is_finite():
        raise ValidationError(f"{field} must be finite", code="load_check_input_invalid")
    return result


def _positive(value: Decimal, *, field: str) -> Decimal:
    if value <= 0:
        raise ValidationError(f"{field} must be positive", code="load_check_input_invalid")
    return value


def _text(value: Decimal) -> str:
    """Exact decimal text without exponent or trailing-zero noise."""
    return format(value.normalize(), "f")


def leg_bearing(
    *,
    total_load_kg: str | int | Decimal,
    leg_count: int,
    ground_bearing_kpa: str | int | Decimal,
    proposed_spreader_side_mm: int | None = None,
) -> Row:
    """Leg load vs ground bearing, with exact spreader sizing."""
    total = _positive(_decimal(total_load_kg, field="total load kg"), field="total load")
    bearing = _positive(
        _decimal(ground_bearing_kpa, field="ground bearing kPa"), field="ground bearing"
    )
    if leg_count <= 0:
        raise ValidationError("leg count must be positive", code="load_check_input_invalid")
    if proposed_spreader_side_mm is not None and proposed_spreader_side_mm <= 0:
        raise ValidationError(
            "proposed spreader side must be positive", code="load_check_input_invalid"
        )
    leg_kg = total / leg_count
    leg_kn = leg_kg * GRAVITY_MS2 / 1000
    required_area = leg_kn / bearing
    # Square side in mm, ceiled to the next 50 mm step, exactly:
    # smallest step multiple whose area covers the required area.
    side_mm = SPREADER_STEP_MM
    while Decimal(side_mm * side_mm) / Decimal(1_000_000) < required_area:
        side_mm += SPREADER_STEP_MM
        if side_mm > 100_000:  # pragma: no cover - absurd input guard
            raise ValidationError(
                "required spreader exceeds 100 m; check the inputs",
                code="load_check_input_invalid",
            )
    assessed_side = proposed_spreader_side_mm or side_mm
    assessed_area = Decimal(assessed_side * assessed_side) / Decimal(1_000_000)
    pressure = leg_kn / assessed_area
    utilisation_bp = round_half_up(Fraction(pressure) / Fraction(bearing) * 10000)
    return {
        "leg_load_kg": _text(leg_kg),
        "leg_load_kn": _text(leg_kn),
        "required_spreader_area_m2": _text(required_area),
        "required_spreader_side_mm": side_mm,
        "assessed_spreader_side_mm": assessed_side,
        "bearing_pressure_kpa": _text(pressure),
        "utilisation_bp": utilisation_bp,
        "bearing_pass": pressure <= bearing,
    }


def wind_ties(
    *,
    facade_area_m2: str | int | Decimal,
    wind_speed_ms: str | int | Decimal,
    solidity_bp: int,
    tie_duty_class: str,
    tie_count: int,
) -> Row:
    """Simplified wind force vs tie duty class capacity, labelled."""
    area = _positive(_decimal(facade_area_m2, field="facade area m2"), field="facade area")
    speed = _decimal(wind_speed_ms, field="wind speed m/s")
    if speed < 0:
        raise ValidationError("wind speed cannot be negative", code="load_check_input_invalid")
    if not 0 <= solidity_bp <= 10000:
        raise ValidationError(
            "solidity must be between 0 and 10000 basis points",
            code="load_check_input_invalid",
        )
    if tie_duty_class not in TIE_ALLOWABLE_KN:
        raise ValidationError(
            f"tie duty class must be one of {', '.join(TIE_DUTY_CLASSES)}",
            code="load_check_input_invalid",
        )
    if tie_count < 0:
        raise ValidationError("tie count cannot be negative", code="load_check_input_invalid")
    pressure_pa = WIND_COEFFICIENT * speed * speed
    force_kn = pressure_pa * area * Decimal(solidity_bp) / Decimal(10000) / 1000
    allowable = TIE_ALLOWABLE_KN[tie_duty_class]
    required = int((force_kn / allowable).to_integral_value(rounding=ROUND_CEILING))
    return {
        "wind_pressure_pa": _text(pressure_pa),
        "wind_force_kn": _text(force_kn),
        "tie_allowable_kn": _text(allowable),
        "required_ties": required,
        "tie_capacity_kn": _text(allowable * tie_count),
        "tie_pass": tie_count >= required,
    }


def run_load_check(
    *,
    total_load_kg: str | int | Decimal,
    leg_count: int,
    ground_bearing_kpa: str | int | Decimal,
    proposed_spreader_side_mm: int | None = None,
    tie_duty_class: str,
    tie_count: int,
    facade_area_m2: str | int | Decimal,
    wind_speed_ms: str | int | Decimal,
    solidity_bp: int,
) -> Row:
    """Both checks together, with assumptions and disclaimer."""
    bearing = leg_bearing(
        total_load_kg=total_load_kg,
        leg_count=leg_count,
        ground_bearing_kpa=ground_bearing_kpa,
        proposed_spreader_side_mm=proposed_spreader_side_mm,
    )
    wind = wind_ties(
        facade_area_m2=facade_area_m2,
        wind_speed_ms=wind_speed_ms,
        solidity_bp=solidity_bp,
        tie_duty_class=tie_duty_class,
        tie_count=tie_count,
    )
    return {
        **bearing,
        **wind,
        "overall_pass": bool(bearing["bearing_pass"]) and bool(wind["tie_pass"]),
        "assumptions": ASSUMPTIONS,
        "disclaimer": DISCLAIMER,
    }
