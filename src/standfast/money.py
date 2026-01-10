"""Money handling: integer cents everywhere, exact parsing at the edge.

Amounts are stored and computed as integer cents so hire charges, deposits
and damage fees never accumulate binary floating-point error. Text input is
parsed with :class:`decimal.Decimal`; a fractional cent is refused rather
than rounded, because quietly rounding a customer's rate is how billing
disputes start.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from fractions import Fraction

from standfast.errors import ValidationError

CENTS_PER_UNIT = 100


def parse_money(text: str, *, field: str = "amount") -> int:
    """Parse a decimal amount such as ``"12.50"`` into integer cents.

    Raises :class:`ValidationError` for anything unparseable, negative, or
    carrying a fraction of a cent.
    """
    cleaned = text.strip()
    if not cleaned:
        raise ValidationError(f"{field} must not be blank", code="money_blank")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValidationError(
            f"{field} is not a valid amount: {text!r}", code="money_invalid"
        ) from None
    if not value.is_finite():
        raise ValidationError(f"{field} is not a finite amount: {text!r}", code="money_invalid")
    if value < 0:
        raise ValidationError(f"{field} must not be negative: {text!r}", code="money_negative")
    cents = value * CENTS_PER_UNIT
    if cents != cents.to_integral_value():
        raise ValidationError(
            f"{field} has a fraction of a cent: {text!r}", code="money_fractional_cent"
        )
    return int(cents)


def format_money(cents: int) -> str:
    """Format integer cents as a plain decimal string, e.g. ``"12.50"``."""
    sign = "-" if cents < 0 else ""
    units, remainder = divmod(abs(cents), CENTS_PER_UNIT)
    return f"{sign}{units}.{remainder:02d}"


def require_non_negative_cents(cents: int, *, field: str) -> int:
    if cents < 0:
        raise ValidationError(f"{field} must not be negative", code="money_negative")
    return cents


def round_half_up(value: Fraction) -> int:
    """Round an exact fraction to the nearest integer, halves up.

    The one rounding rule for derived cents and basis points across
    budgeting, costing, tenders and depreciation, so a half cent is
    treated the same way everywhere it appears.
    """
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def basis_points(numerator: int, denominator: int) -> int | None:
    """``numerator / denominator`` in basis points, half-up.

    The one rate rule: 10000 is 100%, halves round up, and a zero
    (or negative) denominator yields ``None`` -- a rate over no base
    would be invented, so reports state ``null`` beside the counts.
    Capacity utilisation is the deliberate exception and floors at
    its call site, so it never claims a yard or session is full
    before it is.
    """
    if denominator <= 0:
        return None
    return round_half_up(Fraction(numerator * 10_000, denominator))
