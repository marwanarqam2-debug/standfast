"""Migration 46: yard capacity plans.

A plan snapshots every yard location's stated capacity against
the units actually located there, then projects that stock by a
stated growth assumption over a horizon. Overflow and
utilisation are stored per line so the plan a manager approved
can be re-read exactly; rebalancing suggestions are computed
from the stored lines and applying them creates draft transfer
orders exactly once.
"""

from __future__ import annotations

MIGRATION_46 = """
CREATE TABLE capacity_plans (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'applied', 'archived')),
    as_of TEXT NOT NULL,
    horizon_weeks INTEGER NOT NULL CHECK (horizon_weeks BETWEEN 1 AND 104),
    growth_bp INTEGER NOT NULL CHECK (growth_bp BETWEEN -9000 AND 100000),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    applied_by TEXT,
    applied_at TEXT,
    CHECK ((status = 'applied') = (applied_by IS NOT NULL)),
    CHECK ((status = 'applied') = (applied_at IS NOT NULL))
);
CREATE TABLE capacity_plan_lines (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES capacity_plans(id),
    yard_id INTEGER NOT NULL REFERENCES yards(id),
    location_id INTEGER NOT NULL REFERENCES yard_locations(id),
    capacity_units INTEGER NOT NULL CHECK (capacity_units >= 0),
    current_units INTEGER NOT NULL CHECK (current_units >= 0),
    projected_units INTEGER NOT NULL CHECK (projected_units >= 0),
    overflow_units INTEGER NOT NULL CHECK (overflow_units >= 0),
    utilisation_bp INTEGER CHECK (utilisation_bp IS NULL OR utilisation_bp >= 0),
    UNIQUE (plan_id, location_id)
);
CREATE INDEX idx_capacity_plan_lines_plan
    ON capacity_plan_lines(plan_id, overflow_units DESC);
"""
