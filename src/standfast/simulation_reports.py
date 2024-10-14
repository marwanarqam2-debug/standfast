"""Simulation derived work: sensitivity sweeps and scenario clones."""

from __future__ import annotations

from datetime import date

from standfast.errors import StateError, ValidationError
from standfast.simulation import (
    _project,
    _require_change_bp,
    _scenario_row,
    create_scenario,
)
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor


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
        if scenario["status"] != "draft":
            raise StateError(
                f"scenario {scenario['reference']} is {scenario['status']} and cannot run",
                code="simulation_scenario_archived",
            )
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


def clone_scenario(db: Database, *, actor: str, scenario_id: int, name: str) -> Row:
    """Copy a scenario and its purchase lines under a new name.

    The clone is a fresh draft with its own reference; runs are
    not copied, because a run belongs to the assumptions and date
    that produced it. Cloning an archived scenario is allowed --
    that is how a retired what-if comes back for editing.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        source = _scenario_row(conn, scenario_id)
        clone = create_scenario(
            db,
            actor=actor,
            name=name,
            price_change_bp=int(source["price_change_bp"]),
            demand_change_bp=int(source["demand_change_bp"]),
            horizon_weeks=int(source["horizon_weeks"]),
            history_weeks=int(source["history_weeks"]),
            notes=source["notes"],
        )
        conn.execute(
            "INSERT INTO simulation_purchases (scenario_id, component_id,"
            " quantity, unit_cost_cents, created_at)"
            " SELECT ?, component_id, quantity, unit_cost_cents, ?"
            " FROM simulation_purchases WHERE scenario_id = ?",
            (int(clone["id"]), db.now_iso(), scenario_id),
        )
        db.audit(
            conn,
            actor,
            "simulation.scenario_clone",
            "simulation_scenario",
            int(clone["id"]),
            {"source_scenario_id": scenario_id},
        )
        clone["purchase_lines"] = len(
            fetch_all(
                conn,
                "SELECT id FROM simulation_purchases WHERE scenario_id = ?",
                (int(clone["id"]),),
            )
        )
        return clone
