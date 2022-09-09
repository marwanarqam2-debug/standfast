from __future__ import annotations

from standfast.delivery_load import assess_load, suggest_trips

LINES = [
    {"sku": "BOARD", "weight_grams": 10000, "volume_litres": 40, "quantity": 10},
    {"sku": "TUBE", "weight_grams": 5000, "volume_litres": 10, "quantity": 10},
]


def test_assess_both_constraints_exact_boundaries() -> None:
    # 150 kg, 500 litres total.
    exact = assess_load(LINES, payload_kg=150, volume_litres=500)
    assert exact["fits"] is True
    assert exact["excess_grams"] == 0
    assert exact["excess_litres"] == 0
    tight_volume = assess_load(LINES, payload_kg=150, volume_litres=499)
    assert tight_volume["fits"] is False
    assert tight_volume["weight_fits"] is True
    assert tight_volume["volume_fits"] is False
    assert tight_volume["excess_litres"] == 1
    tight_weight = assess_load(LINES, payload_kg=149, volume_litres=500)
    assert tight_weight["excess_grams"] == 1000
    assert tight_weight["volume_fits"] is True


def test_assess_unknowns_flagged() -> None:
    lines = [{"sku": "X", "weight_grams": 0, "volume_litres": 0, "quantity": 3}]
    result = assess_load(lines, payload_kg=None, volume_litres=None)
    assert result["fits"] is None
    assert result["unknown_weight_skus"] == ["X"]
    assert result["unknown_volume_skus"] == ["X"]
    # One recorded capacity still answers for that constraint.
    result = assess_load(LINES, payload_kg=None, volume_litres=400)
    assert result["fits"] is False
    assert result["weight_fits"] is None


def test_suggest_trips_respects_volume() -> None:
    # Weight fits one trip (150kg <= 500kg); volume needs two (500L > 300L).
    suggestion = suggest_trips(LINES, payload_kg=500, volume_litres=300)
    assert suggestion["trips_needed"] == 2
    for trip in suggestion["trips"]:
        assert trip["total_volume_litres"] <= 300
        assert trip["total_weight_grams"] <= 500000
    carried: dict[str, int] = {}
    for trip in suggestion["trips"]:
        for line in trip["lines"]:
            carried[line["sku"]] = carried.get(line["sku"], 0) + line["quantity"]
    assert carried == {"BOARD": 10, "TUBE": 10}


def test_suggest_trips_volume_impossible_and_volume_only() -> None:
    lines = [{"sku": "BIG", "weight_grams": 1000, "volume_litres": 600, "quantity": 1}]
    suggestion = suggest_trips(lines, payload_kg=500, volume_litres=500)
    assert suggestion["impossible_skus"] == ["BIG"]
    assert suggestion["trips_needed"] is None
    # Volume-only vehicle (payload unrecorded) still splits by volume.
    suggestion = suggest_trips(LINES, payload_kg=None, volume_litres=250)
    assert suggestion["trips_needed"] == 2
