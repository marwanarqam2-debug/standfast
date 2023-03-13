"""Facade take-off: counts from design.py, assembly shared with variants.

This module keeps the facade result shape (flat fields, long-standing
JSON) while delegating item weights, totals and crew-hours to
:mod:`standfast.design_assembly`, the one assembly every design kind
uses. The same disclaimer applies: an estimating aid, not structural
certification.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from standfast.design import (
    BRACE_SPAN_BAYS,
    DISCLAIMER,
    TIE_TUBE_LENGTH_M,
    Geometry,
    ScaffoldSpec,
    bracing_counts,
    coupler_counts,
    frame_counts,
    geometry,
    platform_counts,
    tie_count,
)
from standfast.design_assembly import ITEM_KEYS, ITEM_LABELS, TakeOffItem, assemble

__all__ = ["ITEM_KEYS", "ITEM_LABELS", "TakeOff", "TakeOffItem", "takeoff"]
from standfast.design_geometry import (
    board_overhang_warning,
    collect_warnings,
    height_warning,
    part_lift_warning,
)


@dataclass(frozen=True)
class TakeOff:
    """A complete estimating take-off for one scaffold."""

    spec: ScaffoldSpec
    geometry: Geometry
    items: tuple[TakeOffItem, ...]
    total_components: int
    total_weight_kg: float
    erection_crew_hours: float
    dismantle_crew_hours: float
    platform_area_m2: float
    imposed_load_kg_per_boarded_lift: float
    warnings: tuple[str, ...]
    disclaimer: str = DISCLAIMER

    def quantity(self, key: str) -> int:
        for item in self.items:
            if item.key == key:
                return item.quantity
        raise KeyError(key)

    def as_dict(self) -> dict[str, object]:
        spec, geo = self.spec, self.geometry
        return {
            "facade_length_m": float(spec.facade_length_m),
            "height_m": float(spec.height_m),
            "bay_length_m": float(spec.bay_length_m),
            "lift_height_m": float(spec.lift_height_m),
            "width_m": float(spec.width_m),
            "load_class": spec.load_class,
            "load_kg_per_m2": spec.load_kg_per_m2,
            "tie_pattern": spec.tie_pattern,
            "bays": geo.bays,
            "lifts": geo.lifts,
            "boarded_lifts": geo.boarded_lifts,
            "actual_bay_length_m": round(float(geo.actual_bay_length_m), 3),
            "top_lift_height_m": round(float(geo.top_lift_height_m), 3),
            "boards_across": geo.boards_across,
            "platform_area_m2": self.platform_area_m2,
            "imposed_load_kg_per_boarded_lift": self.imposed_load_kg_per_boarded_lift,
            "items": [item.as_dict() for item in self.items],
            "total_components": self.total_components,
            "total_weight_kg": self.total_weight_kg,
            "erection_crew_hours": self.erection_crew_hours,
            "dismantle_crew_hours": self.dismantle_crew_hours,
            "warnings": list(self.warnings),
            "disclaimer": self.disclaimer,
        }


def _lengths_m(
    spec: ScaffoldSpec, geo: Geometry, counts: dict[str, int]
) -> tuple[dict[str, float], dict[str, float]]:
    """Tube and board lengths behind the counts, for shared assembly.

    Tube items weigh by the length actually in the scaffold:
    standards run the full height at every position, ledgers run the
    facade at every lift plus the kicker, transoms cross the width,
    guardrails run the outer face and both ends of each boarded lift,
    diagonals are the hypotenuse of their span and lift height, and
    each tie is allowed a metre of tube. Boards weigh by boarded
    length. Fittings weigh by unit weight in the assembler.
    """
    facade = float(spec.facade_length_m)
    height = float(spec.height_m)
    width = float(spec.width_m)
    lift = float(spec.lift_height_m)
    positions = geo.bays + 1
    facade_diagonals = geo.lifts * math.ceil(geo.bays / BRACE_SPAN_BAYS)
    facade_span = min(BRACE_SPAN_BAYS, geo.bays) * float(geo.actual_bay_length_m)
    diagonal_length = facade_diagonals * math.hypot(facade_span, lift) + 2 * geo.lifts * math.hypot(
        width, lift
    )
    tube_lengths = {
        "standards": 2 * positions * height,
        "ledgers": 2 * facade * (geo.lifts + 1),
        "transoms": positions * geo.lifts * width,
        "guardrails": geo.boarded_lifts * (2 * facade + 4 * width),
        "diagonal_bracing": diagonal_length,
        "ties": counts["ties"] * TIE_TUBE_LENGTH_M,
    }
    board_lengths = {
        "boards": counts["boards"] * float(geo.actual_bay_length_m),
        "toe_boards": geo.boarded_lifts * (facade + 2 * width),
    }
    return tube_lengths, board_lengths


def _warnings(spec: ScaffoldSpec, geo: Geometry) -> tuple[str, ...]:
    part_bay = (
        f"facade does not divide into {spec.bay_length_m} m bays; "
        f"actual bay length is {float(geo.actual_bay_length_m):.3f} m"
        if geo.actual_bay_length_m < spec.bay_length_m
        else None
    )
    access = (
        f"only {geo.boarded_lifts} of {geo.lifts} lifts are boarded; "
        "access between lifts (ladders, stair towers) is not included"
        if geo.boarded_lifts < geo.lifts
        else None
    )
    return collect_warnings(
        part_bay,
        part_lift_warning(spec.height_m, spec.lift_height_m, geo.lifts),
        access,
        board_overhang_warning(spec.width_m),
        height_warning(spec.height_m),
    )


def takeoff(spec: ScaffoldSpec) -> TakeOff:
    """Full take-off for a validated spec: quantities, weight, crew-hours.

    Crew-hours sum the per-component handling minutes in
    :data:`HANDLING_MINUTES` over every item; dismantling is estimated
    at :data:`DISMANTLE_FRACTION` of erection. Imposed load is the load
    class rate times one boarded platform's area -- the load a single
    working lift is priced for, not a promise that every boarded lift
    may carry it simultaneously.
    """
    geo = geometry(spec)
    counts = {**frame_counts(geo), **platform_counts(geo), **bracing_counts(geo)}
    counts["ties"] = tie_count(spec, geo)
    counts.update(coupler_counts(counts, geo))
    tube_lengths, board_lengths = _lengths_m(spec, geo, counts)
    platform_area = float(spec.facade_length_m * spec.width_m)
    assembled = assemble(
        kind="facade",
        title="Independent tied facade scaffold",
        inputs={},
        geometry={},
        counts=counts,
        tube_lengths_m=tube_lengths,
        board_lengths_m=board_lengths,
        platform_area_m2=platform_area,
        imposed_load_kg=platform_area * spec.load_kg_per_m2,
        warnings=_warnings(spec, geo),
    )
    return TakeOff(
        spec=spec,
        geometry=geo,
        items=assembled.items,
        total_components=assembled.total_components,
        total_weight_kg=assembled.total_weight_kg,
        erection_crew_hours=assembled.erection_crew_hours,
        dismantle_crew_hours=assembled.dismantle_crew_hours,
        platform_area_m2=assembled.platform_area_m2,
        imposed_load_kg_per_boarded_lift=assembled.imposed_load_kg,
        warnings=assembled.warnings,
    )
