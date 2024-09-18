"""What-if simulation: price, demand and fleet-purchase scenarios.

A run projects the demand forecast under a scenario's assumptions
and stores the result; live data is never mutated. The arithmetic
is exact (``Fraction`` throughout, cents rounded half-up once at
the total) and the assumptions are stated in every result:

* Forecast units-out per component come from the same series the
  forecasting reports use; the demand change scales them.
* Revenue is served units only: projected mean demand capped at
  the fleet that can serve it (serviceable on hand + on order +
  scenario purchases), at the catalogue weekly rate scaled by the
  price change. Turning work away earns nothing, so a shortfall
  caps revenue instead of inflating it.
* The baseline is the same projection with no changes and no
  purchases, so the delta isolates the scenario.
* Utilisation is unit-weighted served mean over fleet, in basis
  points, ``None`` when there is no fleet.

A projection is not a booking: demand may not follow the forecast
and prices may not hold. Results say so.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from standfast.errors import ConflictError, ValidationError
from standfast.forecast_math import ceil_units, decimal_text, forecast_series
from standfast.forecasting import _history_weeks, demand_by_component, week_start
from standfast.money import require_non_negative_cents, round_half_up
from standfast.references import assign_reference
from standfast.stock_position import stock_positions
from standfast.store import Database, Row, fetch_all, fetch_required, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_status,
    require_text,
)

SCENARIO_STATUSES = ("draft", "archived")
MAX_CHANGE_BP = 100_000
MIN_CHANGE_BP = -9_000
FORECAST_WINDOW_WEEKS = 8


def _scenario_row(conn: sqlite3.Connection, scenario_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM simulation_scenarios WHERE id = ?",
        (scenario_id,),
        f"simulation scenario {scenario_id} does not exist",
        code="simulation_scenario_not_found",
    )


def _require_change_bp(value: int, *, field: str) -> int:
    if not MIN_CHANGE_BP <= value <= MAX_CHANGE_BP:
        raise ValidationError(
            f"{field} must be {MIN_CHANGE_BP} to {MAX_CHANGE_BP} basis points: {value}",
            code="simulation_change_invalid",
        )
    return value


def create_scenario(
    db: Database,
    *,
    actor: str,
    name: str,
    price_change_bp: int = 0,
    demand_change_bp: int = 0,
    horizon_weeks: int = 13,
    history_weeks: int = 26,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="scenario name")
    _require_change_bp(price_change_bp, field="price change")
    _require_change_bp(demand_change_bp, field="demand change")
    require_positive_int(horizon_weeks, field="horizon weeks")
    if horizon_weeks > 104:
        raise ValidationError("horizon is at most 104 weeks", code="simulation_horizon_wide")
    require_positive_int(history_weeks, field="history weeks")
    if not 4 <= history_weeks <= 260:
        raise ValidationError("history must be 4 to 260 weeks", code="simulation_history_invalid")
    with db.transaction() as conn:
        existing = fetch_all(
            conn, "SELECT id FROM simulation_scenarios WHERE name = ?", (clean_name,)
        )
        if existing:
            raise ConflictError(
                f"simulation scenario {clean_name!r} already exists",
                code="simulation_scenario_exists",
            )
        cursor = conn.execute(
            "INSERT INTO simulation_scenarios (reference, name, price_change_bp,"
            " demand_change_bp, horizon_weeks, history_weeks, notes, created_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                price_change_bp,
                demand_change_bp,
                horizon_weeks,
                history_weeks,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        scenario_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "simulation_scenarios", scenario_id, "SCN")
        db.audit(
            conn,
            actor,
            "simulation.scenario_create",
            "simulation_scenario",
            scenario_id,
            {"name": clean_name},
        )
        return _scenario_row(conn, scenario_id)


def list_scenarios(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, SCENARIO_STATUSES, field="scenario status")
    return filtered_rows(
        db,
        "SELECT s.*, (SELECT COUNT(*) FROM simulation_runs r"
        " WHERE r.scenario_id = s.id) AS run_count,"
        " (SELECT COUNT(*) FROM simulation_purchases p"
        " WHERE p.scenario_id = s.id) AS purchase_lines"
        " FROM simulation_scenarios s",
        filters={"s.status = ?": status},
        suffix=" ORDER BY s.id",
    )


def get_scenario(db: Database, scenario_id: int) -> Row:
    with db.read() as conn:
        scenario = _scenario_row(conn, scenario_id)
        scenario["purchases"] = fetch_all(
            conn,
            "SELECT p.*, c.sku, c.name AS component_name"
            " FROM simulation_purchases p"
            " JOIN components c ON c.id = p.component_id"
            " WHERE p.scenario_id = ? ORDER BY c.sku",
            (scenario_id,),
        )
        scenario["runs"] = fetch_all(
            conn,
            "SELECT id, as_of, created_by, created_at FROM simulation_runs"
            " WHERE scenario_id = ? ORDER BY id",
            (scenario_id,),
        )
    return scenario


def archive_scenario(db: Database, *, actor: str, scenario_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        scenario = _scenario_row(conn, scenario_id)
        require_status(
            scenario,
            ("draft",),
            f"scenario {scenario['reference']} is {scenario['status']} and cannot be archived",
            code="simulation_scenario_not_archivable",
        )
        conn.execute(
            "UPDATE simulation_scenarios SET status = 'archived' WHERE id = ?",
            (scenario_id,),
        )
        db.audit(conn, actor, "simulation.scenario_archive", "simulation_scenario", scenario_id)
        return _scenario_row(conn, scenario_id)


def add_purchase(
    db: Database,
    *,
    actor: str,
    scenario_id: int,
    sku: str,
    quantity: int,
    unit_cost_cents: int,
) -> Row:
    """Add or replace one fleet-purchase line on a draft scenario."""
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    require_positive_int(quantity, field="quantity")
    require_non_negative_cents(unit_cost_cents, field="unit cost")
    with db.transaction() as conn:
        scenario = _scenario_row(conn, scenario_id)
        require_status(
            scenario,
            ("draft",),
            f"scenario {scenario['reference']} is {scenario['status']}; purchases cannot change",
            code="simulation_scenario_archived",
        )
        component = require_row(
            conn,
            "SELECT * FROM components WHERE sku = ?",
            (clean_sku,),
            f"component {clean_sku} does not exist",
            code="component_not_found",
        )
        conn.execute(
            "INSERT INTO simulation_purchases (scenario_id, component_id, quantity,"
            " unit_cost_cents, created_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (scenario_id, component_id) DO UPDATE SET"
            " quantity = excluded.quantity, unit_cost_cents = excluded.unit_cost_cents",
            (scenario_id, component["id"], quantity, unit_cost_cents, db.now_iso()),
        )
        db.audit(
            conn,
            actor,
            "simulation.purchase_set",
            "simulation_scenario",
            scenario_id,
            {"sku": clean_sku, "quantity": quantity, "unit_cost_cents": unit_cost_cents},
        )
        return fetch_required(
            conn,
            "SELECT p.*, c.sku FROM simulation_purchases p"
            " JOIN components c ON c.id = p.component_id"
            " WHERE p.scenario_id = ? AND p.component_id = ?",
            (scenario_id, component["id"]),
        )


def remove_purchase(db: Database, *, actor: str, scenario_id: int, sku: str) -> Row:
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        scenario = _scenario_row(conn, scenario_id)
        require_status(
            scenario,
            ("draft",),
            f"scenario {scenario['reference']} is {scenario['status']}; purchases cannot change",
            code="simulation_scenario_archived",
        )
        component = require_row(
            conn,
            "SELECT * FROM components WHERE sku = ?",
            (clean_sku,),
            f"component {clean_sku} does not exist",
            code="component_not_found",
        )
        cursor = conn.execute(
            "DELETE FROM simulation_purchases WHERE scenario_id = ? AND component_id = ?",
            (scenario_id, component["id"]),
        )
        if cursor.rowcount == 0:
            raise ValidationError(
                f"scenario {scenario['reference']} has no purchase line for {clean_sku}",
                code="simulation_purchase_missing",
            )
        db.audit(
            conn,
            actor,
            "simulation.purchase_remove",
            "simulation_scenario",
            scenario_id,
            {"sku": clean_sku},
        )
        return _scenario_row(conn, scenario_id)


def _project(conn: sqlite3.Connection, scenario: Row, *, as_of: date) -> Row:
    """Project one scenario; read-only, exact arithmetic throughout."""
    horizon = int(scenario["horizon_weeks"])
    history = int(scenario["history_weeks"])
    starts = _history_weeks(as_of, history)
    future = [week_start(as_of) + timedelta(weeks=offset) for offset in range(horizon)]
    positions = stock_positions(conn)
    demand = demand_by_component(conn, starts)
    rates = {
        int(row["id"]): int(row["weekly_hire_rate_cents"])
        for row in fetch_all(conn, "SELECT id, weekly_hire_rate_cents FROM components")
    }
    purchases = {
        int(row["component_id"]): row
        for row in fetch_all(
            conn,
            "SELECT * FROM simulation_purchases WHERE scenario_id = ?",
            (scenario["id"],),
        )
    }
    price_factor = Fraction(10_000 + int(scenario["price_change_bp"]), 10_000)
    demand_factor = Fraction(10_000 + int(scenario["demand_change_bp"]), 10_000)

    components: list[Row] = []
    baseline_revenue = Fraction(0)
    projected_revenue = Fraction(0)
    purchase_cost = 0
    served_total = Fraction(0)
    fleet_total = 0
    stock_out_lines = 0
    for position in positions:
        component_id = int(position["component_id"])
        series = demand.get(component_id, [0] * history)
        forecast = forecast_series(starts, series, future, window=FORECAST_WINDOW_WEEKS)
        points = [week.point for week in forecast]
        mean = sum(points, Fraction(0)) / len(points)
        peak = max(points)
        base_fleet = int(position["serviceable_on_hand"]) + int(position["on_order"])
        purchase = purchases.get(component_id)
        bought = int(purchase["quantity"]) if purchase else 0
        if purchase:
            purchase_cost += bought * int(purchase["unit_cost_cents"])
        fleet = base_fleet + bought
        rate = rates.get(component_id, 0)
        baseline_served = min(mean, Fraction(base_fleet))
        projected_mean = mean * demand_factor
        projected_peak = peak * demand_factor
        served = min(projected_mean, Fraction(fleet))
        shortfall = max(0, ceil_units(projected_peak) - fleet)
        if shortfall:
            stock_out_lines += 1
        baseline_revenue += baseline_served * rate * horizon
        projected_revenue += served * rate * price_factor * horizon
        served_total += served
        fleet_total += fleet
        components.append(
            {
                "sku": position["sku"],
                "forecast_mean_units": decimal_text(mean),
                "forecast_peak_units": decimal_text(peak),
                "projected_mean_units": decimal_text(projected_mean),
                "projected_peak_units": decimal_text(projected_peak),
                "fleet_units": fleet,
                "purchase_units": bought,
                "served_mean_units": decimal_text(served),
                "shortfall_units": shortfall,
                "weekly_rate_cents": rate,
            }
        )
    baseline_cents = round_half_up(baseline_revenue)
    projected_cents = round_half_up(projected_revenue)
    utilisation_bp = round_half_up(served_total * 10_000 / fleet_total) if fleet_total else None
    return {
        "label": "projection",
        "as_of": as_of.isoformat(),
        "assumptions": [
            "forecast units-out from the standard demand series",
            f"demand scaled by {scenario['demand_change_bp']} basis points",
            f"catalogue weekly rates scaled by {scenario['price_change_bp']} basis points",
            "revenue on served units only, capped at fleet",
            "fleet is serviceable on hand plus on order plus scenario purchases",
            "a projection, not a booking: demand and prices may not hold",
        ],
        "horizon_weeks": horizon,
        "history_weeks": history,
        "price_change_bp": int(scenario["price_change_bp"]),
        "demand_change_bp": int(scenario["demand_change_bp"]),
        "baseline_revenue_cents": baseline_cents,
        "projected_revenue_cents": projected_cents,
        "revenue_delta_cents": projected_cents - baseline_cents,
        "purchase_cost_cents": purchase_cost,
        "net_benefit_cents": projected_cents - baseline_cents - purchase_cost,
        "utilisation_bp": utilisation_bp,
        "stock_out_lines": stock_out_lines,
        "components": components,
    }


def run_scenario(db: Database, *, actor: str, scenario_id: int, as_of: date) -> Row:
    """Run and store one projection; archived scenarios refuse."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        scenario = _scenario_row(conn, scenario_id)
        require_status(
            scenario,
            ("draft",),
            f"scenario {scenario['reference']} is {scenario['status']} and cannot run",
            code="simulation_scenario_archived",
        )
        result = _project(conn, scenario, as_of=as_of)
        cursor = conn.execute(
            "INSERT INTO simulation_runs (scenario_id, as_of, result_json, created_by,"
            " created_at) VALUES (?, ?, ?, ?, ?)",
            (
                scenario_id,
                as_of.isoformat(),
                json.dumps(result, sort_keys=True),
                actor,
                db.now_iso(),
            ),
        )
        run_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "simulation.run",
            "simulation_scenario",
            scenario_id,
            {"run_id": run_id, "as_of": as_of.isoformat()},
        )
    return {"run_id": run_id, "scenario_id": scenario_id, **result}


def get_run(db: Database, run_id: int) -> Row:
    with db.read() as conn:
        row = require_row(
            conn,
            "SELECT r.*, s.reference AS scenario_reference, s.name AS scenario_name"
            " FROM simulation_runs r"
            " JOIN simulation_scenarios s ON s.id = r.scenario_id"
            " WHERE r.id = ?",
            (run_id,),
            f"simulation run {run_id} does not exist",
            code="simulation_run_not_found",
        )
    result = json.loads(str(row.pop("result_json")))
    return {**row, **result}


def list_runs(db: Database, *, scenario_id: int | None = None) -> list[Row]:
    return filtered_rows(
        db,
        "SELECT r.id, r.scenario_id, s.reference AS scenario_reference,"
        " s.name AS scenario_name, r.as_of, r.created_by, r.created_at"
        " FROM simulation_runs r"
        " JOIN simulation_scenarios s ON s.id = r.scenario_id",
        filters={"r.scenario_id = ?": scenario_id},
        suffix=" ORDER BY r.id",
    )


_COMPARE_KEYS = (
    "baseline_revenue_cents",
    "projected_revenue_cents",
    "revenue_delta_cents",
    "purchase_cost_cents",
    "net_benefit_cents",
    "stock_out_lines",
)


def compare_runs(db: Database, *, run_id: int, other_run_id: int) -> Row:
    """Headline deltas between two stored runs (other minus run)."""
    first = get_run(db, run_id)
    second = get_run(db, other_run_id)
    deltas: dict[str, int | None] = {
        key: int(second[key]) - int(first[key]) for key in _COMPARE_KEYS
    }
    first_util = first["utilisation_bp"]
    second_util = second["utilisation_bp"]
    deltas["utilisation_bp"] = (
        int(second_util) - int(first_util)
        if first_util is not None and second_util is not None
        else None
    )
    return {
        "run_id": run_id,
        "other_run_id": other_run_id,
        "scenario_reference": first["scenario_reference"],
        "other_scenario_reference": second["scenario_reference"],
        "deltas": deltas,
    }
