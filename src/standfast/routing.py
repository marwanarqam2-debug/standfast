"""Route ordering over the operator grid: nearest neighbour + 2-opt.

Distances are straight-line metres between grid points, rounded to
the nearest metre. That is an honest estimate for sequencing stops
and comparing vehicle assignments; it is not road distance and the
docs say so wherever a route is shown.

The optimiser is exact about its own objective: given the distance
matrix, nearest-neighbour builds a tour and 2-opt reversals improve
it until no reversal helps. Ties break on stop id so the same input
always yields the same route.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from standfast.errors import ValidationError


@dataclass(frozen=True)
class GridPoint:
    """A point on the operator grid, metres east/north of origin."""

    x_metres: int
    y_metres: int


def grid_distance_metres(a: GridPoint, b: GridPoint) -> int:
    """Straight-line distance, rounded half-up to whole metres."""
    dx = a.x_metres - b.x_metres
    dy = a.y_metres - b.y_metres
    return math.floor(math.hypot(dx, dy) + 0.5)


def distance_matrix(points: Sequence[GridPoint]) -> list[list[int]]:
    """Pairwise distances; index 0 is conventionally the depot."""
    return [[grid_distance_metres(a, b) for b in points] for a in points]


def tour_distance_metres(matrix: Sequence[Sequence[int]], order: Sequence[int]) -> int:
    """Depot (index 0) out through ``order`` and back to depot."""
    if not order:
        return 0
    total = matrix[0][order[0]] + matrix[order[-1]][0]
    total += sum(matrix[a][b] for a, b in pairwise(order))
    return total


def nearest_neighbour_order(matrix: Sequence[Sequence[int]]) -> list[int]:
    """Greedy tour from the depot; ties break on the lower index."""
    remaining = set(range(1, len(matrix)))
    order: list[int] = []
    current = 0
    while remaining:
        nxt = min(remaining, key=lambda i: (matrix[current][i], i))
        order.append(nxt)
        remaining.remove(nxt)
        current = nxt
    return order


def two_opt_order(matrix: Sequence[Sequence[int]], order: Sequence[int]) -> list[int]:
    """Improve ``order`` by segment reversals until none helps.

    Each pass takes the best improving reversal (largest saving,
    earliest segment on ties) so the result is deterministic.
    """
    best = list(order)
    best_distance = tour_distance_metres(matrix, best)
    improved = True
    while improved:
        improved = False
        candidate: list[int] | None = None
        candidate_distance = best_distance
        for i in range(len(best)):
            for j in range(i + 1, len(best)):
                trial = best[:i] + list(reversed(best[i : j + 1])) + best[j + 1 :]
                distance = tour_distance_metres(matrix, trial)
                if distance < candidate_distance:
                    candidate = trial
                    candidate_distance = distance
        if candidate is not None:
            best = candidate
            best_distance = candidate_distance
            improved = True
    return best


def optimise_order(points: Sequence[GridPoint]) -> list[int]:
    """Stop indices (into ``points``, depot at 0) in visit order."""
    if len(points) < 2:
        return []
    matrix = distance_matrix(points)
    return two_opt_order(matrix, nearest_neighbour_order(matrix))


def drive_minutes(distance_metres: int, *, average_speed_kmh: int) -> int:
    """Whole driving minutes at an assumed average speed, rounded up.

    Rounding up is deliberate: a plan that assumes the fractional
    minute away is a plan that arrives late.
    """
    if average_speed_kmh <= 0:
        raise ValidationError("average speed must be positive", code="dispatch_speed_invalid")
    if distance_metres < 0:
        raise ValidationError("distance cannot be negative", code="dispatch_distance_invalid")
    metres_per_minute = average_speed_kmh * 1000 / 60
    return math.ceil(distance_metres / metres_per_minute)
