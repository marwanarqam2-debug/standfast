"""Take-off assembly: quantities, weight, load and crew-hours.

Split from :mod:`standfast.design` at the assembly seam: design.py
validates the spec and counts components per formula; this module
combines those counts into a priced-ready :class:`TakeOff` with item
weights, imposed load, crew-hour estimates and warnings. The same
disclaimer applies: an estimating aid, not structural certification.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

from standfast.design import (
    BOARD_WEIGHT_KG_PER_M,
    BOARD_WIDTH_M,
    BRACE_SPAN_BAYS,
    DISCLAIMER,
    DISMANTLE_FRACTION,
    FITTING_WEIGHTS_KG,
    HANDLING_MINUTES,
    TIE_TUBE_LENGTH_M,
    TUBE_WEIGHT_KG_PER_M,
    Geometry,
    ScaffoldSpec,
    bracing_counts,
    coupler_counts,
    frame_counts,
    geometry,
    platform_counts,
    tie_count,
)

#: Take-off line items in reporting order: key to human label. The keys
#: are stable identifiers -- quote-from-design maps them to catalogue
#: SKUs -- so they never change spelling once shipped.
ITEM_LABELS: tuple[tuple[str, str], ...] = (
    ("standards", "Standards"),
    ("ledgers", "Ledgers"),
    ("transoms", "Transoms"),
    ("boards", "Scaffold boards"),
    ("toe_boards", "Toe boards"),
    ("guardrails", "Guardrail tubes"),
    ("diagonal_bracing", "Diagonal bracing tubes"),
    ("ties", "Ties"),
    ("couplers_right_angle", "Right-angle couplers"),
    ("couplers_swivel", "Swivel couplers"),
    ("couplers_sleeve", "Sleeve couplers"),
    ("base_plates", "Base plates"),
    ("sole_boards", "Sole boards"),
)

ITEM_KEYS = tuple(key for key, _ in ITEM_LABELS)


@dataclass(frozen=True)
class TakeOffItem:
    key: str
    label: str
    quantity: int
    weight_kg: float

    def as_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "quantity": self.quantity,
            "weight_kg": self.weight_kg,
        }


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


def _item_weights_kg(spec: ScaffoldSpec, geo: Geometry, counts: dict[str, int]) -> dict[str, float]:
    """Estimated weight per item from tube/board lengths and fittings.

    Tube items weigh by the length actually in the scaffold, not by
    piece count: standards run the full height at every position,
    ledgers run the facade at every lift plus the kicker, transoms
    cross the width, guardrails run the outer face and both ends of
    each boarded lift, diagonals are the hypotenuse of their span and
    lift height, and each tie is allowed a metre of tube. Boards weigh
    by boarded length. Fittings use the unit weights in
    :data:`FITTING_WEIGHTS_KG`.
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
    weights = {
        "standards": 2 * positions * height * TUBE_WEIGHT_KG_PER_M,
        "ledgers": 2 * facade * (geo.lifts + 1) * TUBE_WEIGHT_KG_PER_M,
        "transoms": positions * geo.lifts * width * TUBE_WEIGHT_KG_PER_M,
        "boards": counts["boards"] * float(geo.actual_bay_length_m) * BOARD_WEIGHT_KG_PER_M,
        "toe_boards": geo.boarded_lifts * (facade + 2 * width) * BOARD_WEIGHT_KG_PER_M,
        "guardrails": geo.boarded_lifts * (2 * facade + 4 * width) * TUBE_WEIGHT_KG_PER_M,
        "diagonal_bracing": diagonal_length * TUBE_WEIGHT_KG_PER_M,
        "ties": counts["ties"] * TIE_TUBE_LENGTH_M * TUBE_WEIGHT_KG_PER_M,
    }
    for key, unit_weight in FITTING_WEIGHTS_KG.items():
        weights[key] = counts[key] * unit_weight
    return weights


def _warnings(spec: ScaffoldSpec, geo: Geometry) -> tuple[str, ...]:
    warnings: list[str] = []
    if geo.actual_bay_length_m < spec.bay_length_m:
        warnings.append(
            f"facade does not divide into {spec.bay_length_m} m bays; "
            f"actual bay length is {float(geo.actual_bay_length_m):.3f} m"
        )
    if geo.top_lift_height_m < spec.lift_height_m:
        warnings.append(
            f"top lift is part height ({float(geo.top_lift_height_m):.3f} m of "
            f"{spec.lift_height_m} m); standard tubes are still counted per lift"
        )
    if geo.boarded_lifts < geo.lifts:
        warnings.append(
            f"only {geo.boarded_lifts} of {geo.lifts} lifts are boarded; "
            "access between lifts (ladders, stair towers) is not included"
        )
    boarded_width = geo.boards_across * BOARD_WIDTH_M
    if boarded_width > spec.width_m:
        warnings.append(
            f"{geo.boards_across} whole boards cover {boarded_width} m across a "
            f"{spec.width_m} m scaffold; expect board overhang or narrower boards"
        )
    if spec.height_m > Decimal("20"):
        warnings.append(
            "scaffold is over 20 m high; tie pattern, wind loading and foundation "
            "checks need a bespoke design, not this estimate"
        )
    return tuple(warnings)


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
    weights = _item_weights_kg(spec, geo, counts)
    items = tuple(
        TakeOffItem(
            key=key,
            label=label,
            quantity=counts[key],
            weight_kg=round(weights[key], 2),
        )
        for key, label in ITEM_LABELS
    )
    erection_hours = sum(counts[key] * HANDLING_MINUTES[key] for key in ITEM_KEYS) / 60.0
    platform_area = float(spec.facade_length_m * spec.width_m)
    return TakeOff(
        spec=spec,
        geometry=geo,
        items=items,
        total_components=sum(counts.values()),
        total_weight_kg=round(sum(weights.values()), 1),
        erection_crew_hours=round(erection_hours, 2),
        dismantle_crew_hours=round(erection_hours * DISMANTLE_FRACTION, 2),
        platform_area_m2=round(platform_area, 2),
        imposed_load_kg_per_boarded_lift=round(platform_area * spec.load_kg_per_m2, 1),
        warnings=_warnings(spec, geo),
    )
