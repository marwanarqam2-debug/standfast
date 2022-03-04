"""Quote from a design take-off: quantities become priced lines.

The bridge between :mod:`standfast.design` (pure estimating arithmetic)
and :mod:`standfast.quotes` (commercial offers). Each take-off item key
maps to a catalogue SKU; the yard's standard SKUs are the default
mapping, and a caller may override any of them (a yard that stocks
boards as ``BRD-38`` maps ``boards`` to that). Mapping is validated
before anything is written:

* an override naming an unknown take-off key is refused -- a typo must
  not silently fall back to the default SKU;
* every item with a non-zero quantity must resolve to a SKU that
  exists in the catalogue and is active, and *all* missing SKUs are
  named in one error so the catalogue can be fixed in one pass;
* zero-quantity items (sleeve couplers on a single lift) need no SKU
  and produce no line.

The quote stores the full take-off as its design record, so the priced
lines can always be traced back to the dimensions and formulas that
produced them. Lines price at catalogue weekly rates for the quote's
hire weeks. Labour and transport are added afterwards as manual lines,
priced from the take-off's crew-hour and weight estimates by a person,
not invented here.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from standfast.design import ScaffoldSpec
from standfast.errors import ConflictError, ValidationError
from standfast.quotes import add_quote_line, create_quote, load_quote
from standfast.store import Database, Row, fetch_one
from standfast.takeoff import ITEM_KEYS, takeoff
from standfast.validate import require_actor, require_sku

#: Standard catalogue SKUs for each take-off item. A yard creates these
#: components (or overrides the mapping) before quoting from a design.
DEFAULT_SKU_MAPPING: dict[str, str] = {
    "standards": "TUBE-STANDARD",
    "ledgers": "TUBE-LEDGER",
    "transoms": "TUBE-TRANSOM",
    "boards": "BOARD-225",
    "toe_boards": "BOARD-TOE",
    "guardrails": "TUBE-GUARDRAIL",
    "diagonal_bracing": "TUBE-BRACE",
    "ties": "TIE-TUBE",
    "couplers_right_angle": "COUPLER-RA",
    "couplers_swivel": "COUPLER-SWIVEL",
    "couplers_sleeve": "COUPLER-SLEEVE",
    "base_plates": "BASE-PLATE",
    "sole_boards": "SOLE-BOARD",
}


def resolve_sku_mapping(overrides: Mapping[str, str] | None) -> dict[str, str]:
    """Default mapping with validated caller overrides applied."""
    mapping = dict(DEFAULT_SKU_MAPPING)
    for key, sku in (overrides or {}).items():
        clean_key = key.strip().lower()
        if clean_key not in ITEM_KEYS:
            raise ValidationError(
                f"unknown take-off item {key!r}; expected one of {', '.join(ITEM_KEYS)}",
                code="quote_design_mapping_unknown_item",
            )
        mapping[clean_key] = require_sku(sku)
    return mapping


def create_quote_from_design(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    spec: ScaffoldSpec,
    valid_until: date,
    hire_start_date: date,
    hire_end_date: date,
    site_id: int | None = None,
    deposit_cents: int = 0,
    tax_rate_basis_points: int = 0,
    notes: str | None = None,
    sku_mapping: Mapping[str, str] | None = None,
) -> Row:
    """Draft a quote whose component lines come from a design take-off.

    Atomic: the quote, its lines and their audit rows commit together,
    and a missing or retired SKU anywhere in the mapping rolls the
    whole quote back rather than leaving a part-priced draft.
    """
    actor = require_actor(actor)
    result = takeoff(spec)
    mapping = resolve_sku_mapping(sku_mapping)
    wanted = {item.key: mapping[item.key] for item in result.items if item.quantity > 0}
    with db.transaction() as conn:
        catalogue: dict[str, Row] = {}
        for sku in sorted(set(wanted.values())):
            row = fetch_one(conn, "SELECT sku, status FROM components WHERE sku = ?", (sku,))
            if row is not None:
                catalogue[sku] = row
        missing = sorted(f"{key} -> {sku}" for key, sku in wanted.items() if sku not in catalogue)
        if missing:
            raise ValidationError(
                "catalogue is missing components for this take-off: "
                + "; ".join(missing)
                + ". Create them or override the SKU mapping.",
                code="quote_design_sku_missing",
            )
        retired = sorted(
            f"{key} -> {sku}" for key, sku in wanted.items() if catalogue[sku]["status"] != "active"
        )
        if retired:
            raise ConflictError(
                "catalogue components for this take-off are retired: " + "; ".join(retired),
                code="component_retired",
            )
        quote = create_quote(
            db,
            actor=actor,
            customer_id=customer_id,
            site_id=site_id,
            valid_until=valid_until,
            hire_start_date=hire_start_date,
            hire_end_date=hire_end_date,
            deposit_cents=deposit_cents,
            tax_rate_basis_points=tax_rate_basis_points,
            notes=notes,
            design=result.as_dict(),
        )
        quote_id = int(quote["id"])
        for item in result.items:
            if item.quantity == 0:
                continue
            add_quote_line(
                db,
                actor=actor,
                quote_id=quote_id,
                kind="component",
                sku=mapping[item.key],
                description=f"{item.label} (design take-off)",
                quantity=item.quantity,
            )
        return load_quote(conn, quote_id)
