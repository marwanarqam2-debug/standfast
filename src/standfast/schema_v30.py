"""Migration 30: KPI snapshots and thresholds.

Metrics are derived live and therefore forget yesterday. A KPI
snapshot freezes the headline numbers for one day -- exact integer
values, with numerator and denominator stored beside every ratio
so a basis-point figure can always be audited back to the counts
that produced it. One snapshot per day; capturing again the same
day is idempotent unless replacement is explicit.

Thresholds are the operator's guardrails per KPI (a floor, a
ceiling, or both). They are configuration, not history: changing a
threshold never rewrites a snapshot.
"""

from __future__ import annotations

MIGRATION_30 = """
CREATE TABLE kpi_snapshots (
    id INTEGER PRIMARY KEY,
    as_of TEXT NOT NULL UNIQUE,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    replaced_by TEXT,
    replaced_at TEXT
);
CREATE TABLE kpi_snapshot_values (
    id INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES kpi_snapshots(id),
    kpi_key TEXT NOT NULL,
    value INTEGER,
    numerator INTEGER,
    denominator INTEGER,
    unit TEXT NOT NULL,
    UNIQUE (snapshot_id, kpi_key),
    CHECK (denominator IS NULL OR denominator >= 0)
);
CREATE INDEX idx_kpi_values_key ON kpi_snapshot_values(kpi_key, snapshot_id);
CREATE TABLE kpi_thresholds (
    kpi_key TEXT PRIMARY KEY,
    min_value INTEGER,
    max_value INTEGER,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (min_value IS NOT NULL OR max_value IS NOT NULL),
    CHECK (min_value IS NULL OR max_value IS NULL OR min_value <= max_value)
);
"""
