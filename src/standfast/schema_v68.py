"""Migration 68: dismantle planning and component recovery.

Erection plans sequence the build; dismantle plans sequence the
strike in reverse and forecast what comes back. Recovery lines
snapshot the hire's outstanding quantities at plan creation, so
the forecast is stated before anyone touches a coupler, and the
recorded recovered/damaged/lost split is checked against that
snapshot exactly -- accounted units can never exceed issued
units, and the variance is arithmetic, not opinion.
"""

MIGRATION_68 = """
CREATE TABLE dismantle_plans (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    erection_plan_id INTEGER REFERENCES erection_plans(id),
    site_id INTEGER REFERENCES sites(id),
    crew_id INTEGER REFERENCES crews(id),
    vehicle_id INTEGER REFERENCES vehicles(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'completed', 'cancelled')),
    planned_start TEXT NOT NULL,
    planned_end TEXT NOT NULL,
    actual_start TEXT,
    actual_end TEXT,
    created_by TEXT NOT NULL,
    completed_by TEXT,
    completed_at TEXT,
    cancelled_by TEXT,
    cancelled_at TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (planned_end >= planned_start),
    CHECK ((status = 'completed') = (completed_by IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancelled_by IS NOT NULL))
);
CREATE TABLE dismantle_steps (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES dismantle_plans(id),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    kind TEXT NOT NULL CHECK (kind IN (
        'guardrails', 'boards', 'ties', 'bracing', 'lifts', 'standards',
        'base', 'foundation', 'inspection', 'handover', 'other')),
    title TEXT NOT NULL,
    weight_bp INTEGER NOT NULL CHECK (weight_bp BETWEEN 1 AND 10000),
    planned_start TEXT NOT NULL,
    planned_end TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'in_progress', 'completed', 'skipped')),
    actual_start TEXT,
    actual_end TEXT,
    delay_reason TEXT,
    skip_reason TEXT,
    created_at TEXT NOT NULL,
    CHECK (planned_end >= planned_start),
    UNIQUE (plan_id, sequence)
);
CREATE TABLE dismantle_recovery_lines (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES dismantle_plans(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    issued_quantity INTEGER NOT NULL CHECK (issued_quantity >= 0),
    forecast_quantity INTEGER NOT NULL CHECK (forecast_quantity >= 0),
    recovered_quantity INTEGER CHECK (recovered_quantity >= 0),
    damaged_quantity INTEGER CHECK (damaged_quantity >= 0),
    lost_quantity INTEGER CHECK (lost_quantity >= 0),
    recorded_by TEXT,
    recorded_on TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (forecast_quantity <= issued_quantity),
    CHECK ((recovered_quantity IS NULL) = (recorded_by IS NULL)),
    CHECK (recovered_quantity IS NULL OR
        recovered_quantity + damaged_quantity + lost_quantity <= issued_quantity),
    UNIQUE (plan_id, component_id)
);
CREATE INDEX idx_dismantle_status ON dismantle_plans(status, planned_end, id);
CREATE INDEX idx_dismantle_hire ON dismantle_plans(hire_id, id);
CREATE INDEX idx_dismantle_steps_plan ON dismantle_steps(plan_id, sequence);
CREATE INDEX idx_dismantle_recovery_plan ON dismantle_recovery_lines(plan_id, component_id);
"""
