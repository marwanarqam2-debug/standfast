"""Migration 49: subcontractor rates, capacity and defects.

Framework rates are agreed prices with a validity window, kept
beside the single day rate on the subcontractor record: a firm
may price a crew-day, an hour and a fixed job differently, and
the rate that applied is the one whose window covers the date.
Capacity is what the firm says it can field on a date, in crews;
it is compared with issued work, never silently treated as a
booking. Defects link a work order to the snagging it caused, so
the scorecard's quality leg rests on records, not memory.
"""

from __future__ import annotations

MIGRATION_49 = """
CREATE TABLE subcontractor_rates (
    id INTEGER PRIMARY KEY,
    subcontractor_id INTEGER NOT NULL REFERENCES subcontractors(id),
    rate_kind TEXT NOT NULL CHECK (rate_kind IN ('day', 'hour', 'job')),
    description TEXT NOT NULL,
    rate_cents INTEGER NOT NULL CHECK (rate_cents > 0),
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'retired')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_to >= valid_from)
);
CREATE INDEX idx_sub_rates_sub
    ON subcontractor_rates(subcontractor_id, rate_kind, status);

CREATE TABLE subcontractor_capacity (
    id INTEGER PRIMARY KEY,
    subcontractor_id INTEGER NOT NULL REFERENCES subcontractors(id),
    capacity_date TEXT NOT NULL,
    crews_available INTEGER NOT NULL CHECK (crews_available >= 0),
    notes TEXT,
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (subcontractor_id, capacity_date)
);
CREATE INDEX idx_sub_capacity_date
    ON subcontractor_capacity(capacity_date, subcontractor_id);

CREATE TABLE subcontractor_defects (
    id INTEGER PRIMARY KEY,
    subcontractor_id INTEGER NOT NULL REFERENCES subcontractors(id),
    work_order_id INTEGER NOT NULL REFERENCES subcontractor_work_orders(id),
    severity TEXT NOT NULL
        CHECK (severity IN ('minor', 'major', 'critical')),
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'resolved')),
    raised_by TEXT NOT NULL,
    raised_on TEXT NOT NULL,
    resolved_by TEXT,
    resolved_on TEXT,
    resolution TEXT,
    created_at TEXT NOT NULL,
    CHECK (resolved_on IS NULL OR resolved_on >= raised_on),
    CHECK ((status = 'resolved') = (resolved_on IS NOT NULL))
);
CREATE INDEX idx_sub_defects_sub
    ON subcontractor_defects(subcontractor_id, status, severity);
"""
