"""Transport charge arithmetic: base + distance + waiting, in cents.

The tariff is deliberately simple enough to quote over the phone and
audit afterwards:

* a flat **base charge** per trip (loading, paperwork, the first
  half hour of waiting on site);
* a **per-kilometre rate** on the recorded distance, stored as whole
  metres so no float ever touches the money; the distance charge
  rounds half up to the cent;
* **waiting time** beyond the included 30 minutes, charged per
  started 15-minute block.

All amounts are integer cents. The rates used are snapshotted onto the
delivery row, so re-pricing the tariff never rewrites history, and the
stored charge always reconciles: ``charge = base + distance + waiting``
(enforced by a CHECK constraint as well as here).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from standfast.errors import ValidationError
from standfast.money import require_non_negative_cents
from standfast.validate import require_non_negative_int

INCLUDED_WAITING_MINUTES = 30
WAITING_BLOCK_MINUTES = 15
METRES_PER_KM = 1000

DEFAULT_BASE_CENTS = 5000
DEFAULT_PER_KM_CENTS = 150
DEFAULT_WAITING_BLOCK_CENTS = 1250


@dataclass(frozen=True)
class Tariff:
    """The rates a delivery is priced at, snapshotted when planned."""

    base_cents: int = DEFAULT_BASE_CENTS
    per_km_cents: int = DEFAULT_PER_KM_CENTS
    waiting_block_cents: int = DEFAULT_WAITING_BLOCK_CENTS

    def validated(self) -> Tariff:
        require_non_negative_cents(self.base_cents, field="base charge")
        require_non_negative_cents(self.per_km_cents, field="per-kilometre rate")
        require_non_negative_cents(self.waiting_block_cents, field="waiting block charge")
        return self


@dataclass(frozen=True)
class ChargeBreakdown:
    base_cents: int
    distance_cents: int
    waiting_cents: int
    total_cents: int
    waiting_blocks: int
    billable_waiting_minutes: int


def distance_charge_cents(distance_metres: int, per_km_cents: int) -> int:
    """Per-kilometre charge on a metre distance, rounded half up."""
    require_non_negative_int(distance_metres, field="distance")
    require_non_negative_cents(per_km_cents, field="per-kilometre rate")
    return (distance_metres * per_km_cents + METRES_PER_KM // 2) // METRES_PER_KM


def waiting_charge_cents(waiting_minutes: int, waiting_block_cents: int) -> tuple[int, int, int]:
    """Waiting charge as ``(cents, blocks, billable_minutes)``.

    The first :data:`INCLUDED_WAITING_MINUTES` are in the base charge;
    every started :data:`WAITING_BLOCK_MINUTES` block beyond that is
    charged in full, so 31 minutes and 45 minutes cost the same and
    46 minutes costs two blocks.
    """
    require_non_negative_int(waiting_minutes, field="waiting minutes")
    require_non_negative_cents(waiting_block_cents, field="waiting block charge")
    billable = max(0, waiting_minutes - INCLUDED_WAITING_MINUTES)
    blocks = -(-billable // WAITING_BLOCK_MINUTES)  # ceil for non-negative billable
    return blocks * waiting_block_cents, blocks, billable


def calculate_charge(
    *, distance_metres: int, waiting_minutes: int, tariff: Tariff
) -> ChargeBreakdown:
    """The full charge for one trip at a tariff."""
    tariff = tariff.validated()
    distance = distance_charge_cents(distance_metres, tariff.per_km_cents)
    waiting, blocks, billable = waiting_charge_cents(waiting_minutes, tariff.waiting_block_cents)
    return ChargeBreakdown(
        base_cents=tariff.base_cents,
        distance_cents=distance,
        waiting_cents=waiting,
        total_cents=tariff.base_cents + distance + waiting,
        waiting_blocks=blocks,
        billable_waiting_minutes=billable,
    )


def parse_distance_km(text: str, *, field: str = "distance") -> int:
    """Parse a kilometre distance such as ``"12.5"`` into whole metres.

    Exact decimal parsing, like money: a fraction of a metre is
    refused rather than rounded, because the distance is what the
    customer is billed on.
    """
    cleaned = text.strip()
    if not cleaned:
        raise ValidationError(f"{field} must not be blank", code="distance_blank")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValidationError(
            f"{field} is not a valid distance in km: {text!r}", code="distance_invalid"
        ) from None
    if not value.is_finite():
        raise ValidationError(
            f"{field} is not a finite distance: {text!r}", code="distance_invalid"
        )
    if value < 0:
        raise ValidationError(f"{field} must not be negative: {text!r}", code="distance_negative")
    metres = value * METRES_PER_KM
    if metres != metres.to_integral_value():
        raise ValidationError(
            f"{field} has a fraction of a metre: {text!r}", code="distance_fractional_metre"
        )
    return int(metres)


def format_distance_km(distance_metres: int) -> str:
    """Whole metres as a plain kilometre string, e.g. ``"12.500"``."""
    require_non_negative_int(distance_metres, field="distance")
    km, metres = divmod(distance_metres, METRES_PER_KM)
    return f"{km}.{metres:03d}"
