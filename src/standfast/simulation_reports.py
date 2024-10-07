"""Simulation read models: sensitivity sweeps over stored scenarios."""

from __future__ import annotations

from datetime import date

from standfast.errors import ValidationError
from standfast.simulation import _project, _require_change_bp, _scenario_row
from standfast.store import Database, Row


def sensitivity(
    db: Database,
    *,
    scenario_id: int,
    as_of: date,
    price_steps_bp: list[int],
) -> Row:
    """Project one scenario across price steps, storing nothing.

    Each step replaces the scenario's price change; demand,
    horizon and purchases stay as configured. Steps are sorted
    and de-duplicated so the table reads left to right, and the
    whole sweep is a projection under the same assumptions as a
    stored run.
    """
    if not price_steps_bp:
        raise ValidationError("at least one price step is required", code="simulation_steps_empty")
    if len(price_steps_bp) > 25:
        raise ValidationError("at most 25 price steps per sweep", code="simulation_steps_wide")
    steps = sorted({_require_change_bp(step, field="price step") for step in price_steps_bp})
    with db.read() as conn:
        scenario = _scenario_row(conn, scenario_id)
        rows = []
        for step in steps:
            variant = {**scenario, "price_change_bp": step}
            result = _project(conn, variant, as_of=as_of)
            rows.append(
                {
                    "price_change_bp": step,
                    "projected_revenue_cents": result["projected_revenue_cents"],
                    "revenue_delta_cents": result["revenue_delta_cents"],
                    "net_benefit_cents": result["net_benefit_cents"],
                    "utilisation_bp": result["utilisation_bp"],
                    "stock_out_lines": result["stock_out_lines"],
                }
            )
    return {
        "label": "projection",
        "scenario_id": scenario_id,
        "scenario_reference": scenario["reference"],
        "as_of": as_of.isoformat(),
        "steps": rows,
    }
