"""Migration 37: erection plans and sequenced steps.

A plan sequences the build of one scaffold: steps in order, each
with a progress weight in basis points (the plan's weights sum to
10000 before activation, so progress is exact), planned and actual
dates, an optional crew and kit, and hold points -- steps that
cannot complete without an inspection sign-off. Delay reasons are
recorded when a step completes late, never reconstructed later.
"""

from __future__ import annotations

MIGRATION_37 = """
CREATE TABLE erection_plans (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    design_id INTEGER REFERENCES designs(id),
    hire_id INTEGER REFERENCES hires(id),
    site_id INTEGER REFERENCES sites(id),
    crew_id INTEGER REFERENCES crews(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'completed', 'cancelled')),
    planned_start TEXT NOT NULL,
    planned_end TEXT NOT NULL CHECK (planned_end >= planned_start),
    actual_start TEXT,
    actual_end TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_by TEXT,
    completed_at TEXT,
    cancelled_by TEXT,
    cancelled_at TEXT,
    cancel_reason TEXT,
    CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL)),
    CHECK (actual_end IS NULL OR actual_start IS NOT NULL)
);
CREATE INDEX idx_erection_plans_status ON erection_plans(status, planned_start);
CREATE INDEX idx_erection_plans_hire ON erection_plans(hire_id);
CREATE TABLE erection_steps (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES erection_plans(id),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other'
        CHECK (kind IN ('foundation', 'base', 'standards', 'lifts',
                        'bracing', 'ties', 'boards', 'guardrails',
                        'inspection', 'handover', 'other')),
    planned_start TEXT NOT NULL,
    planned_end TEXT NOT NULL CHECK (planned_end >= planned_start),
    actual_start TEXT,
    actual_end TEXT,
    weight_bp INTEGER NOT NULL CHECK (weight_bp BETWEEN 1 AND 10000),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'in_progress', 'completed', 'skipped')),
    hold_point INTEGER NOT NULL DEFAULT 0 CHECK (hold_point IN (0, 1)),
    inspection_id INTEGER REFERENCES inspections(id),
    signoff_by TEXT,
    signoff_at TEXT,
    crew_id INTEGER REFERENCES crews(id),
    kit_id INTEGER REFERENCES kits(id),
    delay_reason TEXT,
    skip_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (plan_id, sequence),
    CHECK ((status = 'skipped') = (skip_reason IS NOT NULL)),
    CHECK (status != 'completed' OR actual_end IS NOT NULL),
    CHECK (status != 'in_progress' OR actual_start IS NOT NULL)
);
CREATE INDEX idx_erection_steps_plan ON erection_steps(plan_id, sequence);
CREATE INDEX idx_erection_steps_status ON erection_steps(status, planned_end);
"""
