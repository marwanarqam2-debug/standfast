"""Migration 67: pricing experiments.

A price experiment must never silently reprice anyone. The
experiment names a control and a variant price list, both of
which already exist; customers are assigned to an arm by a
stated deterministic hash, and assignment alone changes no
customer's price list and no resolved rate. Outcomes are
recorded against the arm the customer was assigned to, so the
comparison is exact. Only an explicit apply, after a segregated
conclusion to adopt, moves variant-arm customers onto the
variant list -- once, counted, and audited.
"""

MIGRATION_67 = """
CREATE TABLE pricing_experiments (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    hypothesis TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'running', 'concluded', 'applied', 'cancelled')),
    control_price_list_id INTEGER NOT NULL REFERENCES price_lists(id),
    variant_price_list_id INTEGER NOT NULL REFERENCES price_lists(id),
    allocation_bp INTEGER NOT NULL CHECK (allocation_bp BETWEEN 1 AND 9999),
    salt TEXT NOT NULL,
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    created_by TEXT NOT NULL,
    started_by TEXT,
    started_on TEXT,
    concluded_by TEXT,
    concluded_on TEXT,
    decision TEXT CHECK (decision IN ('adopt', 'reject', 'inconclusive')),
    conclusion TEXT,
    applied_by TEXT,
    applied_on TEXT,
    applied_customer_count INTEGER CHECK (applied_customer_count >= 0),
    cancelled_by TEXT,
    cancelled_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (control_price_list_id != variant_price_list_id),
    CHECK (ends_on >= starts_on),
    CHECK (status NOT IN ('running', 'concluded', 'applied') OR started_by IS NOT NULL),
    CHECK ((status IN ('concluded', 'applied')) = (concluded_by IS NOT NULL)),
    CHECK ((status IN ('concluded', 'applied')) = (decision IS NOT NULL)),
    CHECK (status != 'applied' OR decision = 'adopt'),
    CHECK ((status = 'applied') = (applied_by IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancelled_by IS NOT NULL)),
    CHECK (concluded_by IS NULL OR concluded_by != created_by)
);
CREATE TABLE pricing_experiment_assignments (
    id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL REFERENCES pricing_experiments(id),
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    arm TEXT NOT NULL CHECK (arm IN ('control', 'variant')),
    bucket_bp INTEGER NOT NULL CHECK (bucket_bp BETWEEN 0 AND 9999),
    assigned_by TEXT NOT NULL,
    assigned_on TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (experiment_id, customer_id)
);
CREATE TABLE pricing_experiment_outcomes (
    id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL REFERENCES pricing_experiments(id),
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    arm TEXT NOT NULL CHECK (arm IN ('control', 'variant')),
    hire_id INTEGER REFERENCES hires(id),
    revenue_cents INTEGER NOT NULL CHECK (revenue_cents >= 0),
    recorded_by TEXT NOT NULL,
    recorded_on TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_experiment_status
    ON pricing_experiments(status, ends_on, id);
CREATE INDEX idx_experiment_assignment_arm
    ON pricing_experiment_assignments(experiment_id, arm, customer_id);
CREATE INDEX idx_experiment_outcome_arm
    ON pricing_experiment_outcomes(experiment_id, arm, customer_id);
"""
