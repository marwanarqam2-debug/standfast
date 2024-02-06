"""Generic take-off assembly shared by every non-facade design kind.

A design kind supplies component counts and the tube/board lengths
behind them; this module turns that into items with weights, totals,
crew-hours and the disclaimer, so birdcage, stair tower, loading bay,
cantilever and chimney saddle all report in the same shape the facade
take-off does. Estimating aid only, not structural certification.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from standfast.design import (
    BOARD_WEIGHT_KG_PER_M,
    DISCLAIMER,
    DISMANTLE_FRACTION,
    FITTING_WEIGHTS_KG,
    HANDLING_MINUTES,
    TUBE_WEIGHT_KG_PER_M,
)

#: Take-off line items in reporting order: key to human label. The
#: keys are stable identifiers -- quote-from-design maps them to
#: catalogue SKUs -- so they never change spelling once shipped.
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


#: Labels for items only the variant designs use, merged over the
#: facade item labels so every key a variant counts has one label.
VARIANT_LABELS: dict[str, str] = {
    **dict(ITEM_LABELS),
    "stair_treads": "Stair treads",
    "landing_boards": "Landing boards",
    "gates": "Loading gates",
    "ballast_blocks": "Ballast blocks (25 kg)",
    "anchors": "Anchors",
    "needles": "Needle beams",
    "ladders": "Access ladders",
    "roof_beams": "Roof beams",
    "rafters": "Rafters",
    "purlins": "Purlins",
    "sheeting_sheets": "Sheeting sheets",
    "props": "Props",
    "head_plates": "Head plates",
}

#: Items weighed by tube length in the structure, not by piece count.
TUBE_ITEMS = frozenset(
    {
        "standards",
        "ledgers",
        "transoms",
        "guardrails",
        "diagonal_bracing",
        "ties",
        "roof_beams",
        "rafters",
        "purlins",
        "props",
    }
)
#: Items weighed by board length.
BOARD_ITEMS = frozenset({"boards", "toe_boards", "landing_boards"})


@dataclass(frozen=True)
class VariantTakeOff:
    """A complete estimating take-off for one variant scaffold."""

    kind: str
    title: str
    inputs: dict[str, object]
    geometry: dict[str, object]
    items: tuple[TakeOffItem, ...]
    total_components: int
    total_weight_kg: float
    erection_crew_hours: float
    dismantle_crew_hours: float
    platform_area_m2: float
    imposed_load_kg: float
    warnings: tuple[str, ...]
    extras: dict[str, object] = field(default_factory=dict)
    disclaimer: str = DISCLAIMER

    def quantity(self, key: str) -> int:
        for item in self.items:
            if item.key == key:
                return item.quantity
        return 0

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "title": self.title,
            "inputs": self.inputs,
            "geometry": self.geometry,
            "items": [item.as_dict() for item in self.items],
            "total_components": self.total_components,
            "total_weight_kg": self.total_weight_kg,
            "erection_crew_hours": self.erection_crew_hours,
            "dismantle_crew_hours": self.dismantle_crew_hours,
            "platform_area_m2": self.platform_area_m2,
            "imposed_load_kg": self.imposed_load_kg,
            "warnings": list(self.warnings),
            "extras": self.extras,
            "disclaimer": self.disclaimer,
        }


def couplers_for(counts: dict[str, int], *, standard_joints: int) -> dict[str, int]:
    """Coupler counts from the tubes joined, as on the facade take-off.

    Right-angle couplers: two per ledger, transom, guardrail and tie.
    Swivel: two per diagonal. Sleeve: one per standard joint between
    lifts, which the caller counts for its own layout.
    """
    return {
        "couplers_right_angle": 2
        * (
            counts.get("ledgers", 0)
            + counts.get("transoms", 0)
            + counts.get("guardrails", 0)
            + counts.get("ties", 0)
        ),
        "couplers_swivel": 2 * counts.get("diagonal_bracing", 0),
        "couplers_sleeve": standard_joints,
    }


def assemble(
    *,
    kind: str,
    title: str,
    inputs: dict[str, object],
    geometry: dict[str, object],
    counts: dict[str, int],
    tube_lengths_m: dict[str, float],
    board_lengths_m: dict[str, float],
    platform_area_m2: float,
    imposed_load_kg: float,
    warnings: tuple[str, ...],
    extras: dict[str, object] | None = None,
) -> VariantTakeOff:
    """Build items, weights and crew-hours from counts and lengths.

    Tube and board items weigh by the length actually in the
    structure; everything else (couplers, plates, treads, ballast)
    weighs by the fixed unit weights. A counted item with no length
    and no unit weight is a programming error and raises, rather than
    silently weighing nothing.
    """
    items: list[TakeOffItem] = []
    for key in sorted(counts, key=_item_order):
        quantity = counts[key]
        if key in TUBE_ITEMS:
            weight = tube_lengths_m[key] * TUBE_WEIGHT_KG_PER_M
        elif key in BOARD_ITEMS:
            weight = board_lengths_m[key] * BOARD_WEIGHT_KG_PER_M
        elif key in FITTING_WEIGHTS_KG:
            weight = quantity * FITTING_WEIGHTS_KG[key]
        else:  # pragma: no cover - guarded by the variant tests
            raise KeyError(f"no weight rule for design item {key!r}")
        items.append(
            TakeOffItem(
                key=key,
                label=VARIANT_LABELS[key],
                quantity=quantity,
                weight_kg=round(weight, 2),
            )
        )
    erection_hours = sum(counts[key] * HANDLING_MINUTES[key] for key in counts) / 60.0
    return VariantTakeOff(
        kind=kind,
        title=title,
        inputs=inputs,
        geometry=geometry,
        items=tuple(items),
        total_components=sum(counts.values()),
        total_weight_kg=round(sum(item.weight_kg for item in items), 1),
        erection_crew_hours=round(erection_hours, 2),
        dismantle_crew_hours=round(erection_hours * DISMANTLE_FRACTION, 2),
        platform_area_m2=round(platform_area_m2, 2),
        imposed_load_kg=round(imposed_load_kg, 1),
        warnings=warnings,
        extras=extras or {},
    )


def _item_order(key: str) -> int:
    order = list(VARIANT_LABELS)
    return order.index(key) if key in order else len(order)
