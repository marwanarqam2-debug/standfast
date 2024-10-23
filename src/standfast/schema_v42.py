"""Migration 42: stock optimisation runs.

An optimisation run freezes its assumptions (service level, review
period, demand history window) and one line per active component:
the exact demand statistics it saw, the safety stock the formula
produced, the recommended fleet, and the capital required to get
there. Freezing the line matters -- a recommendation quoted to a
director must be reproducible after demand moves on. Applying a
run creates draft purchase orders; it never sends them.
"""

from __future__ import annotations

MIGRATION_42 = """
CREATE TABLE optimisation_runs (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'applied', 'archived')),
    as_of TEXT NOT NULL,
    service_level_bp INTEGER NOT NULL
        CHECK (service_level_bp BETWEEN 5000 AND 9999),
    review_days INTEGER NOT NULL DEFAULT 7
        CHECK (review_days BETWEEN 1 AND 90),
    history_weeks INTEGER NOT NULL DEFAULT 26
        CHECK (history_weeks BETWEEN 4 AND 260),
    default_lead_days INTEGER NOT NULL DEFAULT 14
        CHECK (default_lead_days BETWEEN 0 AND 365),
    total_capital_cents INTEGER NOT NULL DEFAULT 0
        CHECK (total_capital_cents >= 0),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    applied_by TEXT,
    applied_at TEXT,
    CHECK ((status = 'applied') = (applied_at IS NOT NULL))
);
CREATE TABLE optimisation_lines (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES optimisation_runs(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    supplier_id INTEGER REFERENCES suppliers(id),
    lead_days INTEGER NOT NULL CHECK (lead_days >= 0),
    lead_source TEXT NOT NULL
        CHECK (lead_source IN ('supplier', 'run_default')),
    mean_weekly_demand TEXT NOT NULL,
    demand_variance TEXT NOT NULL,
    safety_stock INTEGER NOT NULL CHECK (safety_stock >= 0),
    cycle_stock INTEGER NOT NULL CHECK (cycle_stock >= 0),
    recommended_fleet INTEGER NOT NULL CHECK (recommended_fleet >= 0),
    serviceable_on_hand INTEGER NOT NULL,
    committed_demand INTEGER NOT NULL,
    available INTEGER NOT NULL,
    on_order INTEGER NOT NULL CHECK (on_order >= 0),
    position INTEGER NOT NULL,
    reorder_quantity INTEGER NOT NULL CHECK (reorder_quantity >= 0),
    unit_cost_cents INTEGER NOT NULL CHECK (unit_cost_cents >= 0),
    cost_source TEXT NOT NULL
        CHECK (cost_source IN ('supplier', 'replacement')),
    capital_cents INTEGER NOT NULL CHECK (capital_cents >= 0),
    purchase_order_id INTEGER REFERENCES purchase_orders(id),
    UNIQUE (run_id, component_id)
);
CREATE INDEX idx_optimisation_lines_run
    ON optimisation_lines(run_id, reorder_quantity);
CREATE INDEX idx_optimisation_runs_status
    ON optimisation_runs(status, as_of);
"""
