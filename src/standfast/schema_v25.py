"""Migration 25: credit score snapshots.

A score is a point-in-time judgement from payment behaviour; the
snapshot freezes the inputs' summary (component points, band,
recommended limit) so a later argument about why credit was refused
can be answered from the record, not from recollection. Scores are
advisory unless the operator turns on ``credit.block_poor_score``.
"""

from __future__ import annotations

MIGRATION_25 = """
CREATE TABLE credit_score_snapshots (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    as_of TEXT NOT NULL,
    score INTEGER CHECK (score BETWEEN 0 AND 1000),
    band TEXT NOT NULL
        CHECK (band IN ('strong', 'good', 'watch', 'poor', 'insufficient_history')),
    timeliness_points INTEGER NOT NULL CHECK (timeliness_points BETWEEN 0 AND 400),
    overdue_points INTEGER NOT NULL CHECK (overdue_points BETWEEN 0 AND 200),
    utilisation_points INTEGER NOT NULL CHECK (utilisation_points BETWEEN 0 AND 200),
    tenure_points INTEGER NOT NULL CHECK (tenure_points BETWEEN 0 AND 100),
    volume_points INTEGER NOT NULL CHECK (volume_points BETWEEN 0 AND 100),
    issued_invoices INTEGER NOT NULL CHECK (issued_invoices >= 0),
    settled_invoices INTEGER NOT NULL CHECK (settled_invoices >= 0),
    overdue_invoices INTEGER NOT NULL CHECK (overdue_invoices >= 0),
    outstanding_cents INTEGER NOT NULL CHECK (outstanding_cents >= 0),
    credit_limit_cents INTEGER NOT NULL CHECK (credit_limit_cents >= 0),
    recommended_limit_cents INTEGER NOT NULL CHECK (recommended_limit_cents >= 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((score IS NULL) = (band = 'insufficient_history'))
);
CREATE INDEX idx_credit_snapshots_customer
    ON credit_score_snapshots(customer_id, as_of, id);
"""
