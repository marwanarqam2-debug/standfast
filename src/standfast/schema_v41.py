"""Migration 41: what-if simulation scenarios and runs.

A scenario is a named set of assumptions -- a price change and a
demand change in basis points, a horizon, and optional fleet
purchases -- that a run projects against the demand forecast
without touching live data. Runs are stored with their full result
and assumptions so a projection quoted in a meeting can be
reproduced and compared later; the numbers are labelled
projections, never bookings.
"""

from __future__ import annotations

MIGRATION_41 = """
CREATE TABLE simulation_scenarios (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'archived')),
    price_change_bp INTEGER NOT NULL DEFAULT 0
        CHECK (price_change_bp BETWEEN -9000 AND 100000),
    demand_change_bp INTEGER NOT NULL DEFAULT 0
        CHECK (demand_change_bp BETWEEN -9000 AND 100000),
    horizon_weeks INTEGER NOT NULL DEFAULT 13
        CHECK (horizon_weeks BETWEEN 1 AND 104),
    history_weeks INTEGER NOT NULL DEFAULT 26
        CHECK (history_weeks BETWEEN 4 AND 260),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE simulation_purchases (
    id INTEGER PRIMARY KEY,
    scenario_id INTEGER NOT NULL
        REFERENCES simulation_scenarios(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_cents INTEGER NOT NULL CHECK (unit_cost_cents >= 0),
    created_at TEXT NOT NULL,
    UNIQUE (scenario_id, component_id)
);
CREATE TABLE simulation_runs (
    id INTEGER PRIMARY KEY,
    scenario_id INTEGER NOT NULL
        REFERENCES simulation_scenarios(id),
    as_of TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_simulation_purchases_scenario
    ON simulation_purchases(scenario_id);
CREATE INDEX idx_simulation_runs_scenario
    ON simulation_runs(scenario_id, id);
"""
