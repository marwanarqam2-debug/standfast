"""Migration 21: budgets, cost-centre allocations, job cost estimates.

A budget is a named run of whole calendar months starting at
``start_month`` (``YYYY-MM``). Lines are one amount per category per
month; categories are a closed list whose revenue/cost kind lives in
the service, so a line can never disagree with itself about which
side of the ledger it is on. Amounts are non-negative cents: a cost
budget of -500 is a data-entry error, not a saving.

Allocations split a budget across yards (cost centres) in basis
points. The service keeps the total at or under 10000; the schema
keeps each share sane. Job cost estimates record what a hire or job
was expected to cost, by element, so actuals have something honest
to be compared against.
"""

from __future__ import annotations

MIGRATION_21 = """
CREATE TABLE budgets (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    start_month TEXT NOT NULL
        CHECK (start_month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
               AND CAST(substr(start_month, 6, 2) AS INTEGER) BETWEEN 1 AND 12),
    months INTEGER NOT NULL CHECK (months BETWEEN 1 AND 36),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'closed')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    activated_by TEXT,
    activated_at TEXT,
    closed_by TEXT,
    closed_at TEXT,
    CHECK (status != 'active' OR activated_by IS NOT NULL),
    CHECK (status != 'closed' OR closed_by IS NOT NULL)
);
CREATE INDEX idx_budgets_status ON budgets(status, start_month);
CREATE TABLE budget_lines (
    id INTEGER PRIMARY KEY,
    budget_id INTEGER NOT NULL REFERENCES budgets(id),
    category TEXT NOT NULL CHECK (category IN (
        'hire_revenue', 'transport_revenue', 'other_revenue',
        'labour', 'fuel', 'repairs', 'cross_hire', 'subcontractors',
        'purchases', 'other_cost')),
    month TEXT NOT NULL
        CHECK (month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
               AND CAST(substr(month, 6, 2) AS INTEGER) BETWEEN 1 AND 12),
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (budget_id, category, month)
);
CREATE INDEX idx_budget_lines_budget ON budget_lines(budget_id, month, category);
CREATE TABLE budget_allocations (
    budget_id INTEGER NOT NULL REFERENCES budgets(id),
    yard_id INTEGER NOT NULL REFERENCES yards(id),
    allocation_bp INTEGER NOT NULL CHECK (allocation_bp BETWEEN 1 AND 10000),
    PRIMARY KEY (budget_id, yard_id)
);
CREATE TABLE job_cost_estimates (
    id INTEGER PRIMARY KEY,
    hire_id INTEGER REFERENCES hires(id),
    job_id INTEGER REFERENCES jobs(id),
    labour_cents INTEGER NOT NULL DEFAULT 0 CHECK (labour_cents >= 0),
    transport_cents INTEGER NOT NULL DEFAULT 0 CHECK (transport_cents >= 0),
    materials_cents INTEGER NOT NULL DEFAULT 0 CHECK (materials_cents >= 0),
    other_cents INTEGER NOT NULL DEFAULT 0 CHECK (other_cents >= 0),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_by TEXT,
    updated_at TEXT,
    CHECK ((hire_id IS NULL) != (job_id IS NULL))
);
CREATE UNIQUE INDEX idx_cost_estimates_hire
    ON job_cost_estimates(hire_id) WHERE hire_id IS NOT NULL;
CREATE UNIQUE INDEX idx_cost_estimates_job
    ON job_cost_estimates(job_id) WHERE job_id IS NOT NULL;
"""
