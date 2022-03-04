"""Scaffold take-off arithmetic: exact cases, edges and loud validation."""

from __future__ import annotations

from decimal import Decimal

import pytest

from standfast.design import (
    bracing_counts,
    coupler_counts,
    frame_counts,
    geometry,
    make_spec,
    platform_counts,
    tie_count,
)
from standfast.errors import ValidationError


def test_geometry_exact_division() -> None:
    spec = make_spec(facade_length_m="10", height_m="6")
    geo = geometry(spec)
    assert geo.bays == 5
    assert geo.lifts == 3
    assert geo.boarded_lifts == 3  # defaults to every lift
    assert geo.actual_bay_length_m == Decimal("2")
    assert geo.top_lift_height_m == Decimal("2")
    assert geo.boards_across == 6  # ceil(1.2 / 0.225)


def test_geometry_rounds_part_bay_and_part_lift_up() -> None:
    spec = make_spec(facade_length_m="10.5", height_m="6.5", bay_length_m="2", lift_height_m="2")
    geo = geometry(spec)
    assert geo.bays == 6
    assert geo.actual_bay_length_m == Decimal("1.75")
    assert geo.lifts == 4
    assert geo.top_lift_height_m == Decimal("0.5")


def test_geometry_single_bay_single_lift() -> None:
    geo = geometry(make_spec(facade_length_m="1.8", height_m="1.5", boarded_lifts=1))
    assert (geo.bays, geo.lifts, geo.boarded_lifts) == (1, 1, 1)


def test_boarded_lifts_may_be_fewer_than_lifts() -> None:
    geo = geometry(make_spec(facade_length_m="10", height_m="8", boarded_lifts=2))
    assert geo.lifts == 4
    assert geo.boarded_lifts == 2


def test_boarded_lifts_cannot_exceed_lifts() -> None:
    spec = make_spec(facade_length_m="10", height_m="4", boarded_lifts=3)
    with pytest.raises(ValidationError) as raised:
        geometry(spec)
    assert raised.value.code == "boarded_lifts_exceed_lifts"
    assert raised.value.exit_code == 2


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"facade_length_m": "0", "height_m": "6"}, "dimension_out_of_range"),
        ({"facade_length_m": "-3", "height_m": "6"}, "dimension_out_of_range"),
        ({"facade_length_m": "501", "height_m": "6"}, "dimension_out_of_range"),
        ({"facade_length_m": "10", "height_m": "101"}, "dimension_out_of_range"),
        ({"facade_length_m": "ten", "height_m": "6"}, "dimension_invalid"),
        ({"facade_length_m": "NaN", "height_m": "6"}, "dimension_invalid"),
        ({"facade_length_m": "10", "height_m": "6", "width_m": "0.5"}, "dimension_out_of_range"),
        (
            {"facade_length_m": "10", "height_m": "6", "lift_height_m": "2.6"},
            "dimension_out_of_range",
        ),
        ({"facade_length_m": "10", "height_m": "6", "load_class": "extreme"}, "load_class_invalid"),
        (
            {"facade_length_m": "10", "height_m": "6", "tie_pattern": "sparse"},
            "tie_pattern_invalid",
        ),
        (
            {"facade_length_m": "10", "height_m": "6", "boarded_lifts": 0},
            "boarded_lifts_invalid",
        ),
    ],
)
def test_spec_validation_fails_loudly(kwargs: dict, code: str) -> None:
    with pytest.raises(ValidationError) as raised:
        make_spec(**kwargs)  # type: ignore[arg-type]
    assert raised.value.code == code


def test_heavy_loading_refuses_long_bays() -> None:
    with pytest.raises(ValidationError) as raised:
        make_spec(facade_length_m="10", height_m="6", bay_length_m="2.4", load_class="heavy")
    assert raised.value.code == "bay_length_exceeds_load_class"
    # The same bay is fine for light access work.
    spec = make_spec(facade_length_m="10", height_m="6", bay_length_m="2.4", load_class="light")
    assert spec.load_kg_per_m2 == 75


def test_load_classes_carry_kg_per_square_metre() -> None:
    assert make_spec(facade_length_m="10", height_m="6", load_class="light").load_kg_per_m2 == 75
    assert make_spec(facade_length_m="10", height_m="6", load_class="medium").load_kg_per_m2 == 200
    assert make_spec(facade_length_m="10", height_m="6", load_class="heavy").load_kg_per_m2 == 300


def test_frame_counts_exact_case() -> None:
    # 10 m facade, 6 m high, 2 m bays, 2 m lifts: 5 bays, 3 lifts,
    # 6 standard positions per row.
    geo = geometry(make_spec(facade_length_m="10", height_m="6"))
    assert frame_counts(geo) == {
        "standards": 36,  # 2 rows x 6 positions x 3 lifts
        "ledgers": 40,  # 2 rows x 5 bays x (3 lifts + kicker)
        "transoms": 18,  # 6 positions x 3 lifts
        "base_plates": 12,
        "sole_boards": 12,
    }


def test_frame_counts_single_bay_single_lift() -> None:
    geo = geometry(make_spec(facade_length_m="1.8", height_m="1.5"))
    assert frame_counts(geo) == {
        "standards": 4,
        "ledgers": 4,  # one bay, both rows, lift plus kicker
        "transoms": 2,
        "base_plates": 4,
        "sole_boards": 4,
    }


def test_platform_counts_exact_case() -> None:
    # 5 bays, 3 boarded lifts, 6 boards across a 1.2 m width.
    geo = geometry(make_spec(facade_length_m="10", height_m="6"))
    assert platform_counts(geo) == {
        "boards": 90,  # 5 bays x 3 lifts x 6 across
        "toe_boards": 21,  # 3 lifts x (5 outer + 2 ends)
        "guardrails": 42,  # 3 lifts x (2 rails x 5 bays + 2 rails x 2 ends)
    }


def test_platform_counts_follow_boarded_lifts_not_lifts() -> None:
    geo = geometry(make_spec(facade_length_m="10", height_m="8", boarded_lifts=1, width_m="0.9"))
    assert geo.lifts == 4
    assert geo.boards_across == 4  # exactly 0.9 / 0.225
    assert platform_counts(geo) == {"boards": 20, "toe_boards": 7, "guardrails": 14}


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("every_bay_every_lift", 18),  # 6 positions x 3 lifts
        ("alternate_bay_every_lift", 9),  # 3 positions x 3 lifts
        ("every_bay_alternate_lift", 12),  # 6 positions x 2 levels
        ("alternate_bay_alternate_lift", 6),  # 3 positions x 2 levels
    ],
)
def test_tie_patterns(pattern: str, expected: int) -> None:
    spec = make_spec(facade_length_m="10", height_m="6", tie_pattern=pattern)
    assert tie_count(spec, geometry(spec)) == expected


def test_bracing_and_couplers_exact_case() -> None:
    spec = make_spec(facade_length_m="10", height_m="6")
    geo = geometry(spec)
    counts = {**frame_counts(geo), **platform_counts(geo), **bracing_counts(geo)}
    counts["ties"] = tie_count(spec, geo)
    assert counts["diagonal_bracing"] == 12  # 6 facade (2 per lift) + 6 ends (2 per lift)
    assert coupler_counts(counts, geo) == {
        # 2 x (40 ledgers + 18 transoms + 42 guardrails + 6 ties)
        "couplers_right_angle": 212,
        "couplers_swivel": 24,
        "couplers_sleeve": 24,  # 2 rows x 6 positions x 2 joints
    }


def test_single_lift_needs_no_sleeve_couplers() -> None:
    spec = make_spec(facade_length_m="1.8", height_m="1.5")
    geo = geometry(spec)
    counts = {**frame_counts(geo), **platform_counts(geo), **bracing_counts(geo)}
    counts["ties"] = tie_count(spec, geo)
    assert counts["ties"] == 1  # alternate/alternate on 1 bay, 1 lift
    assert coupler_counts(counts, geo)["couplers_sleeve"] == 0


def test_takeoff_exact_case_totals() -> None:
    from standfast.design import DISCLAIMER
    from standfast.takeoff import takeoff

    result = takeoff(make_spec(facade_length_m="10", height_m="6"))
    quantities = {item.key: item.quantity for item in result.items}
    assert quantities == {
        "standards": 36,
        "ledgers": 40,
        "transoms": 18,
        "boards": 90,
        "toe_boards": 21,
        "guardrails": 42,
        "diagonal_bracing": 12,
        "ties": 6,
        "couplers_right_angle": 212,
        "couplers_swivel": 24,
        "couplers_sleeve": 24,
        "base_plates": 12,
        "sole_boards": 12,
    }
    assert result.total_components == sum(quantities.values())
    assert result.platform_area_m2 == 12.0  # 10 m x 1.2 m
    assert result.imposed_load_kg_per_boarded_lift == 2400.0  # 12 m2 x 200 kg/m2
    assert result.disclaimer == DISCLAIMER
    assert "not structural certification" in result.disclaimer


def test_takeoff_weight_and_crew_hours_are_derived() -> None:
    from standfast.takeoff import takeoff

    result = takeoff(make_spec(facade_length_m="10", height_m="6"))
    # Item weights sum to the total (within per-item rounding).
    assert abs(sum(item.weight_kg for item in result.items) - result.total_weight_kg) < 0.1
    assert result.total_weight_kg > 0
    # Handling minutes: standards/ledgers/guardrails 3, transoms/boards/
    # toe/base/sole 2, diagonals 4, ties 5, couplers 0.5.
    minutes = (
        36 * 3
        + 40 * 3
        + 18 * 2
        + 90 * 2
        + 21 * 2
        + 42 * 3
        + 12 * 4
        + 6 * 5
        + (212 + 24 + 24) * 0.5
        + 12 * 2
        + 12 * 2
    )
    assert result.erection_crew_hours == round(minutes / 60, 2)
    assert result.dismantle_crew_hours == round(minutes / 60 * 0.6, 2)


def test_takeoff_warnings_name_the_assumptions() -> None:
    from standfast.takeoff import takeoff

    result = takeoff(
        make_spec(facade_length_m="10.5", height_m="6.5", boarded_lifts=2, width_m="1.2")
    )
    joined = " ".join(result.warnings)
    assert "actual bay length" in joined
    assert "top lift is part height" in joined
    assert "only 2 of 4 lifts are boarded" in joined
    assert "board overhang" in joined


def test_takeoff_as_dict_is_json_ready() -> None:
    import json

    from standfast.takeoff import takeoff

    payload = takeoff(make_spec(facade_length_m="10", height_m="6")).as_dict()
    assert json.loads(json.dumps(payload))["bays"] == 5
    assert payload["load_kg_per_m2"] == 200
    assert len(payload["items"]) == 13  # type: ignore[arg-type]
