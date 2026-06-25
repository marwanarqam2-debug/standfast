"""Migration 70: customer health snapshots.

The health score itself is derived live from payment, dispute,
utilisation and tenure records; a snapshot freezes one day's
score and its components so trend is arithmetic over stored
values, not a recomputation over history that has since moved.
Component basis points are stored beside the score, with the
payment component nullable: a customer with no due invoices has
no payment record, and the snapshot says so instead of
inventing one.
"""

MIGRATION_70 = """
CREATE TABLE customer_health_snapshots (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    as_of TEXT NOT NULL,
    score_bp INTEGER NOT NULL CHECK (score_bp BETWEEN 0 AND 10000),
    band TEXT NOT NULL CHECK (band IN ('strong', 'stable', 'watch', 'at_risk')),
    payment_bp INTEGER CHECK (payment_bp BETWEEN 0 AND 10000),
    disputes_bp INTEGER NOT NULL CHECK (disputes_bp BETWEEN 0 AND 10000),
    utilisation_bp INTEGER NOT NULL CHECK (utilisation_bp BETWEEN 0 AND 10000),
    tenure_bp INTEGER NOT NULL CHECK (tenure_bp BETWEEN 0 AND 10000),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (customer_id, as_of)
);
CREATE INDEX idx_health_customer ON customer_health_snapshots(customer_id, as_of);
CREATE INDEX idx_health_band ON customer_health_snapshots(band, score_bp, id);
"""
