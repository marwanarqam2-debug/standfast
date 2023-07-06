"""Routing maths: exact small cases for NN + 2-opt."""

from __future__ import annotations

import pytest

from standfast.errors import ValidationError
from standfast.routing import (
    GridPoint,
    distance_matrix,
    drive_minutes,
    grid_distance_metres,
    nearest_neighbour_order,
    optimise_order,
    tour_distance_metres,
    two_opt_order,
)


def test_grid_distance_rounds_half_up() -> None:
    assert grid_distance_metres(GridPoint(0, 0), GridPoint(3000, 4000)) == 5000
    assert grid_distance_metres(GridPoint(0, 0), GridPoint(1, 1)) == 1
    assert grid_distance_metres(GridPoint(-1000, 0), GridPoint(1000, 0)) == 2000


def test_nearest_neighbour_ties_break_on_index() -> None:
    points = [GridPoint(0, 0), GridPoint(1000, 0), GridPoint(-1000, 0), GridPoint(0, 5000)]
    matrix = distance_matrix(points)
    assert nearest_neighbour_order(matrix)[0] == 1


def test_two_opt_uncrosses_a_bow_tie() -> None:
    # Square corners: depot at origin corner, stops at other corners.
    points = [
        GridPoint(0, 0),
        GridPoint(1000, 0),
        GridPoint(1000, 1000),
        GridPoint(0, 1000),
    ]
    matrix = distance_matrix(points)
    crossed = [2, 1, 3]
    improved = two_opt_order(matrix, crossed)
    assert tour_distance_metres(matrix, improved) == 4000
    assert optimise_order(points) == improved


def test_optimise_empty_and_single() -> None:
    assert optimise_order([GridPoint(0, 0)]) == []
    assert optimise_order([GridPoint(0, 0), GridPoint(500, 0)]) == [1]
    assert tour_distance_metres(distance_matrix([GridPoint(0, 0)]), []) == 0


def test_drive_minutes_rounds_up_and_validates() -> None:
    assert drive_minutes(40_000, average_speed_kmh=40) == 60
    assert drive_minutes(40_001, average_speed_kmh=40) == 61
    assert drive_minutes(0, average_speed_kmh=40) == 0
    with pytest.raises(ValidationError):
        drive_minutes(1000, average_speed_kmh=0)
    with pytest.raises(ValidationError):
        drive_minutes(-1, average_speed_kmh=40)
