"""Scaffold design take-off: estimating quantities from facade dimensions.

This module is a pure calculator for an *independent tied scaffold* -- two
rows of standards (inner and outer) tied back to the building, boarded
platforms at the lifts the estimator chooses, guardrails and toe boards on
every boarded lift. Given the facade length, height, nominal bay length,
lift height, scaffold width, boarded lifts, load class and tie pattern it
derives the component quantities a yard would need to quote the job:
standards, ledgers, transoms, boards, toe boards, guardrails, couplers,
base plates, sole boards, ties and diagonal bracing, plus an estimated
total weight and erection crew-hours.

**This is an estimating aid, not structural certification.** The formulas
below are transparent rules of thumb for pricing and stock planning. They
do not check wind loading, tie pull-out strength, foundation bearing,
standard buckling or any other structural requirement, and they are no
substitute for a competent scaffold design to the applicable standard
(for example TG20 or a bespoke design by a qualified engineer). Every
result carries that disclaimer, and the CLI prints it.

Rounding rules are explicit and conservative for an estimator: bays and
lifts round *up* to whole numbers (a part bay still needs its standards),
boards across the width round up to whole boards, and every component
count is a whole number. Dimensions are :class:`decimal.Decimal` so a
facade of exactly 10 m in 2 m bays is exactly five bays, never five bays
plus a floating-point sliver. Invalid input fails loudly with a typed
error; nothing is clamped into range.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from standfast.errors import ValidationError

#: Printed with every take-off, in text and JSON alike.
DISCLAIMER = (
    "Estimating aid only: quantities, weights and crew-hours are rules of "
    "thumb for quoting and stock planning, not structural certification. "
    "A competent scaffold design is still required before erection."
)

#: Imposed load each class is priced for, in kg per square metre of
#: boarded platform. Light is access-only work, medium is general
#: building work with materials, heavy is masonry and similar dense
#: loading. These are estimating assumptions, stated here so a quote can
#: be audited against them.
LOAD_CLASSES: dict[str, int] = {"light": 75, "medium": 200, "heavy": 300}

#: Longest nominal bay the estimator will price for each load class.
#: Heavier loading on longer bays is exactly where a rule of thumb stops
#: being safe to quote from, so it is refused rather than extrapolated.
MAX_BAY_LENGTH_M: dict[str, Decimal] = {
    "light": Decimal("3.0"),
    "medium": Decimal("2.4"),
    "heavy": Decimal("2.0"),
}

#: How ties back to the building are patterned along the facade and up
#: its height. ``alternate`` means every second standard position or
#: every second lift, always including the first.
TIE_PATTERNS = (
    "every_bay_every_lift",
    "alternate_bay_every_lift",
    "every_bay_alternate_lift",
    "alternate_bay_alternate_lift",
)

#: A standard scaffold board is 225 mm wide; platforms are boarded with
#: whole boards across the width, so the boarded width may overhang the
#: nominal scaffold width slightly (reported as a warning).
BOARD_WIDTH_M = Decimal("0.225")

#: 48.3 mm x 3.2 mm steel tube, the scaffold tube this yard stocks.
TUBE_WEIGHT_KG_PER_M = 4.37
#: 225 mm x 38 mm timber board, per metre of length.
BOARD_WEIGHT_KG_PER_M = 4.3
#: Assumed length of tube in each tie back to the building.
TIE_TUBE_LENGTH_M = 1.0
#: Facade diagonal bracing is assumed to span at most this many bays.
BRACE_SPAN_BAYS = 4

#: Unit weights for fittings, in kg.
FITTING_WEIGHTS_KG: dict[str, float] = {
    "couplers_right_angle": 1.1,
    "couplers_swivel": 1.2,
    "couplers_sleeve": 1.3,
    "base_plates": 1.6,
    "sole_boards": 2.2,
}

#: Erection handling time per component, in minutes, used only for the
#: crew-hour estimate. Couplers are quick; ties and diagonals take
#: positioning and checking, so they carry more time.
HANDLING_MINUTES: dict[str, float] = {
    "standards": 3.0,
    "ledgers": 3.0,
    "transoms": 2.0,
    "boards": 2.0,
    "toe_boards": 2.0,
    "guardrails": 3.0,
    "diagonal_bracing": 4.0,
    "ties": 5.0,
    "couplers_right_angle": 0.5,
    "couplers_swivel": 0.5,
    "couplers_sleeve": 0.5,
    "base_plates": 2.0,
    "sole_boards": 2.0,
}

#: Dismantling is estimated at this fraction of erection time: the
#: scaffold comes down faster than it went up, but not by half.
DISMANTLE_FRACTION = 0.6

DimensionInput = Decimal | int | float | str


def _dimension(value: DimensionInput, *, field: str) -> Decimal:
    """Parse a dimension in metres exactly, refusing nonsense loudly."""
    if isinstance(value, bool):
        raise ValidationError(f"{field} must be a length in metres", code="dimension_invalid")
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(
            f"{field} must be a length in metres: {value!r}", code="dimension_invalid"
        ) from None
    if not parsed.is_finite():
        raise ValidationError(f"{field} must be finite: {value!r}", code="dimension_invalid")
    return parsed


def _bounded(value: DimensionInput, *, field: str, minimum: Decimal, maximum: Decimal) -> Decimal:
    parsed = _dimension(value, field=field)
    if parsed < minimum or parsed > maximum:
        raise ValidationError(
            f"{field} must be between {minimum} m and {maximum} m: {parsed} m",
            code="dimension_out_of_range",
        )
    return parsed


@dataclass(frozen=True)
class ScaffoldSpec:
    """Validated inputs to a take-off. Build via :func:`make_spec`."""

    facade_length_m: Decimal
    height_m: Decimal
    bay_length_m: Decimal
    lift_height_m: Decimal
    width_m: Decimal
    boarded_lifts: int | None
    load_class: str
    tie_pattern: str

    @property
    def load_kg_per_m2(self) -> int:
        return LOAD_CLASSES[self.load_class]


def make_spec(
    *,
    facade_length_m: DimensionInput,
    height_m: DimensionInput,
    bay_length_m: DimensionInput = "2.0",
    lift_height_m: DimensionInput = "2.0",
    width_m: DimensionInput = "1.2",
    boarded_lifts: int | None = None,
    load_class: str = "medium",
    tie_pattern: str = "alternate_bay_alternate_lift",
) -> ScaffoldSpec:
    """Validate take-off inputs, refusing anything outside estimating range.

    Bounds exist so a typo (a 600 m facade, a 20 m lift) fails at the
    terminal instead of producing a confident, wrong quote. The bay
    length limit depends on the load class: heavy loading is only
    priced on bays up to 2.0 m.
    """
    clean_load = load_class.strip().lower()
    if clean_load not in LOAD_CLASSES:
        raise ValidationError(
            f"load class must be one of {', '.join(LOAD_CLASSES)}: {load_class!r}",
            code="load_class_invalid",
        )
    clean_tie = tie_pattern.strip().lower()
    if clean_tie not in TIE_PATTERNS:
        raise ValidationError(
            f"tie pattern must be one of {', '.join(TIE_PATTERNS)}: {tie_pattern!r}",
            code="tie_pattern_invalid",
        )
    if boarded_lifts is not None and (
        isinstance(boarded_lifts, bool) or not isinstance(boarded_lifts, int) or boarded_lifts < 1
    ):
        raise ValidationError(
            "boarded lifts must be a positive whole number", code="boarded_lifts_invalid"
        )
    spec = ScaffoldSpec(
        facade_length_m=_bounded(
            facade_length_m,
            field="facade length",
            minimum=Decimal("0.1"),
            maximum=Decimal("500"),
        ),
        height_m=_bounded(height_m, field="height", minimum=Decimal("0.1"), maximum=Decimal("100")),
        bay_length_m=_bounded(
            bay_length_m, field="bay length", minimum=Decimal("0.5"), maximum=Decimal("3.0")
        ),
        lift_height_m=_bounded(
            lift_height_m, field="lift height", minimum=Decimal("1.0"), maximum=Decimal("2.5")
        ),
        width_m=_bounded(width_m, field="width", minimum=Decimal("0.6"), maximum=Decimal("2.5")),
        boarded_lifts=boarded_lifts,
        load_class=clean_load,
        tie_pattern=clean_tie,
    )
    max_bay = MAX_BAY_LENGTH_M[clean_load]
    if spec.bay_length_m > max_bay:
        raise ValidationError(
            f"bay length {spec.bay_length_m} m exceeds the {max_bay} m estimating "
            f"limit for {clean_load} loading; shorten the bays or lighten the load class",
            code="bay_length_exceeds_load_class",
        )
    return spec


@dataclass(frozen=True)
class Geometry:
    """Derived bay/lift geometry: whole bays and lifts, rounded up."""

    bays: int
    lifts: int
    boarded_lifts: int
    actual_bay_length_m: Decimal
    top_lift_height_m: Decimal
    boards_across: int


def geometry(spec: ScaffoldSpec) -> Geometry:
    """Derive bays, lifts and boarded lifts from a validated spec.

    ``bays = ceil(facade / bay length)`` and the actual bay is the facade
    shared equally, so it is never longer than nominal.
    ``lifts = ceil(height / lift height)``; the top lift may be part
    height. Boarded lifts default to every lift and may not exceed the
    lifts that exist. Boards across the width round up to whole
    225 mm boards.
    """
    bays = math.ceil(spec.facade_length_m / spec.bay_length_m)
    lifts = math.ceil(spec.height_m / spec.lift_height_m)
    boarded = spec.boarded_lifts if spec.boarded_lifts is not None else lifts
    if boarded > lifts:
        raise ValidationError(
            f"boarded lifts ({boarded}) cannot exceed lifts ({lifts}) for a "
            f"{spec.height_m} m scaffold in {spec.lift_height_m} m lifts",
            code="boarded_lifts_exceed_lifts",
        )
    return Geometry(
        bays=bays,
        lifts=lifts,
        boarded_lifts=boarded,
        actual_bay_length_m=spec.facade_length_m / bays,
        top_lift_height_m=spec.height_m - (lifts - 1) * spec.lift_height_m,
        boards_across=math.ceil(spec.width_m / BOARD_WIDTH_M),
    )


def frame_counts(geo: Geometry) -> dict[str, int]:
    """Standards, ledgers, transoms, base plates and sole boards.

    Two rows of standards (inner and outer) stand at every bay division,
    so there are ``2 * (bays + 1)`` standard positions, each built from
    one tube per lift: ``standards = 2 * (bays + 1) * lifts`` pieces.
    Ledgers run longitudinally along both rows at the top of every lift
    plus a kicker lift at the base, one tube per bay:
    ``ledgers = 2 * bays * (lifts + 1)``. A transom crosses the width at
    every standard position at every lift:
    ``transoms = (bays + 1) * lifts``. Every standard foot stands on a
    base plate on a sole board: ``2 * (bays + 1)`` of each.
    """
    positions = geo.bays + 1
    return {
        "standards": 2 * positions * geo.lifts,
        "ledgers": 2 * geo.bays * (geo.lifts + 1),
        "transoms": positions * geo.lifts,
        "base_plates": 2 * positions,
        "sole_boards": 2 * positions,
    }


def platform_counts(geo: Geometry) -> dict[str, int]:
    """Boards, toe boards and guardrails for the boarded lifts.

    Each boarded lift is a platform ``bays`` long and ``boards_across``
    whole 225 mm boards wide, one board length per bay:
    ``boards = bays * boarded_lifts * boards_across``. Toe boards edge
    the platform on the outer face and both ends:
    ``toe_boards = boarded_lifts * (bays + 2)`` pieces. Guardrails are
    two rails (top and mid) along the outer face and both ends of every
    boarded lift: ``guardrails = boarded_lifts * (2 * bays + 4)`` tubes.
    The inner face is the building, so it carries neither toe boards nor
    guardrails in this independent tied layout.
    """
    boarded = geo.boarded_lifts
    return {
        "boards": geo.bays * boarded * geo.boards_across,
        "toe_boards": boarded * (geo.bays + 2),
        "guardrails": boarded * (2 * geo.bays + 4),
    }


def tie_count(spec: ScaffoldSpec, geo: Geometry) -> int:
    """Ties back to the building under the chosen pattern.

    Ties sit at standard positions along the facade and at lift levels
    up its height. ``every_bay`` ties at all ``bays + 1`` positions;
    ``alternate_bay`` ties at the first position and every second one
    after it (``floor(bays / 2) + 1`` positions). ``every_lift`` ties at
    every lift; ``alternate_lift`` at the first lift and every second
    one after it (``ceil(lifts / 2)`` levels). The count is positions
    times levels. This prices the ties; whether that pattern is
    structurally sufficient for the building, height and wind exposure
    is a design question this estimator deliberately does not answer.
    """
    positions = geo.bays + 1 if spec.tie_pattern.startswith("every_bay") else geo.bays // 2 + 1
    levels = geo.lifts if spec.tie_pattern.endswith("every_lift") else math.ceil(geo.lifts / 2)
    return positions * levels


def bracing_counts(geo: Geometry) -> dict[str, int]:
    """Diagonal bracing tubes: facade diagonals plus end diagonals.

    One facade diagonal is allowed per lift for every
    :data:`BRACE_SPAN_BAYS` bays (rounded up, so a short facade still
    gets one), and one transverse diagonal at each end per lift:
    ``diagonal_bracing = lifts * (ceil(bays / 4) + 2)``.
    """
    facade = geo.lifts * math.ceil(geo.bays / BRACE_SPAN_BAYS)
    ends = 2 * geo.lifts
    return {"diagonal_bracing": facade + ends}


def coupler_counts(counts: dict[str, int], geo: Geometry) -> dict[str, int]:
    """Couplers by type, derived from the tubes they join.

    Right-angle couplers join ledgers, transoms and guardrails to
    standards (two per tube) and each tie to the scaffold and the
    building anchor (two per tie). Swivel couplers fix diagonal bracing
    (two per diagonal, since diagonals meet standards at an angle).
    Sleeve couplers join standard tubes between lifts: two rows times
    bay positions times the joints between lifts, so a single-lift
    scaffold needs none.
    """
    return {
        "couplers_right_angle": 2
        * (counts["ledgers"] + counts["transoms"] + counts["guardrails"] + counts["ties"]),
        "couplers_swivel": 2 * counts["diagonal_bracing"],
        "couplers_sleeve": 2 * (geo.bays + 1) * max(0, geo.lifts - 1),
    }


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
