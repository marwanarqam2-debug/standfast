"""Transport charge arithmetic: exact cents at every boundary."""

from __future__ import annotations

import pytest

from standfast.errors import ValidationError
from standfast.transport_charges import (
    Tariff,
    calculate_charge,
    distance_charge_cents,
    format_distance_km,
    parse_distance_km,
    waiting_charge_cents,
)


def test_default_tariff_charge() -> None:
    charge = calculate_charge(distance_metres=12500, waiting_minutes=0, tariff=Tariff())
    assert charge.base_cents == 5000
    assert charge.distance_cents == 1875  # 12.5 km at 150 cents/km
    assert charge.waiting_cents == 0
    assert charge.total_cents == 6875


def test_distance_charge_rounds_half_up() -> None:
    # 1 metre at 150/km is 0.15 cents: rounds down. 10 m is 1.5: up.
    assert distance_charge_cents(1, 150) == 0
    assert distance_charge_cents(10, 150) == 2
    assert distance_charge_cents(30, 150) == 5  # 4.5 -> 5, never to even
    assert distance_charge_cents(0, 150) == 0
    assert distance_charge_cents(1000, 0) == 0


def test_waiting_blocks_boundaries() -> None:
    assert waiting_charge_cents(0, 1250) == (0, 0, 0)
    assert waiting_charge_cents(30, 1250) == (0, 0, 0)  # included half hour
    assert waiting_charge_cents(31, 1250) == (1250, 1, 1)  # first started block
    assert waiting_charge_cents(45, 1250) == (1250, 1, 15)
    assert waiting_charge_cents(46, 1250) == (2500, 2, 16)
    assert waiting_charge_cents(120, 1250) == (7500, 6, 90)


def test_charge_reconciles_and_validates() -> None:
    tariff = Tariff(base_cents=4000, per_km_cents=200, waiting_block_cents=1000)
    charge = calculate_charge(distance_metres=3333, waiting_minutes=50, tariff=tariff)
    assert charge.distance_cents == 667  # 666.6 rounds up
    assert charge.waiting_cents == 2000
    assert charge.total_cents == charge.base_cents + charge.distance_cents + charge.waiting_cents
    with pytest.raises(ValidationError):
        calculate_charge(distance_metres=-1, waiting_minutes=0, tariff=tariff)
    with pytest.raises(ValidationError):
        calculate_charge(distance_metres=0, waiting_minutes=-5, tariff=tariff)
    with pytest.raises(ValidationError):
        calculate_charge(distance_metres=0, waiting_minutes=0, tariff=Tariff(base_cents=-1))


def test_parse_and_format_distance() -> None:
    assert parse_distance_km("12.5") == 12500
    assert parse_distance_km("0") == 0
    assert parse_distance_km(" 3.125 ") == 3125
    assert format_distance_km(12500) == "12.500"
    assert format_distance_km(0) == "0.000"
    for bad in ("", "abc", "-1", "1.0001", "inf", "nan"):
        with pytest.raises(ValidationError):
            parse_distance_km(bad)
    with pytest.raises(ValidationError):
        format_distance_km(-1)
