"""Migration 9: stocktakes and their count lines.

Kept in its own module so :mod:`standfast.migrations` stays readable;
the SQL is append-only history exactly like the earlier migrations.

A stocktake snapshots what the system believes is at each location
(``expected_quantity``) so counters can record what is actually there
(``counted_quantity``) without the expectation moving under them.
Variance is a generated column -- counted minus expected -- so it can
never disagree with the two quantities it derives from. The
replacement cost is snapshotted per line, so valuing a variance uses
the price at count time, not whatever the catalogue says later.

Segregation is partly in the schema (the approver is never the
submitter, a recount is never by the original counter) and partly in
the service (the approver is never any line's counter), because the
second rule spans rows.
"""

from __future__ import annotations

MIGRATION_9 = """
CREATE TABLE stocktakes (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    yard_id INTEGER REFERENCES yards(id),
    location_id INTEGER REFERENCES yard_locations(id),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'counting', 'review', 'approved', 'cancelled')),
    blind_count INTEGER NOT NULL DEFAULT 0 CHECK (blind_count IN (0, 1)),
    recount_threshold_units INTEGER NOT NULL DEFAULT 10
        CHECK (recount_threshold_units >= 0),
    recount_threshold_value_cents INTEGER NOT NULL DEFAULT 0
        CHECK (recount_threshold_value_cents >= 0),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    submitted_by TEXT,
    submitted_at TEXT,
    approved_by TEXT,
    approved_at TEXT,
    cancelled_by TEXT,
    cancelled_at TEXT,
    cancel_reason TEXT,
    CHECK (location_id IS NULL OR yard_id IS NOT NULL),
    CHECK (status NOT IN ('review', 'approved')
           OR (submitted_by IS NOT NULL AND submitted_at IS NOT NULL)),
    CHECK (status != 'approved'
           OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
    CHECK (approved_by IS NULL OR submitted_by IS NULL
           OR approved_by != submitted_by),
    CHECK (status != 'cancelled'
           OR (cancelled_by IS NOT NULL AND cancelled_at IS NOT NULL
               AND cancel_reason IS NOT NULL))
);
CREATE TABLE stocktake_lines (
    id INTEGER PRIMARY KEY,
    stocktake_id INTEGER NOT NULL REFERENCES stocktakes(id),
    location_id INTEGER NOT NULL REFERENCES yard_locations(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    condition_pool TEXT NOT NULL DEFAULT 'serviceable'
        CHECK (condition_pool IN ('serviceable', 'damaged')),
    expected_quantity INTEGER NOT NULL CHECK (expected_quantity >= 0),
    counted_quantity INTEGER CHECK (counted_quantity IS NULL OR counted_quantity >= 0),
    variance_quantity INTEGER GENERATED ALWAYS AS (
        CASE WHEN counted_quantity IS NULL THEN NULL
             ELSE counted_quantity - expected_quantity END
    ) STORED,
    replacement_cost_cents INTEGER NOT NULL DEFAULT 0
        CHECK (replacement_cost_cents >= 0),
    counted_by TEXT,
    counted_at TEXT,
    recount_required INTEGER NOT NULL DEFAULT 0 CHECK (recount_required IN (0, 1)),
    recount_quantity INTEGER CHECK (recount_quantity IS NULL OR recount_quantity >= 0),
    recount_by TEXT,
    recount_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (stocktake_id, location_id, component_id, condition_pool),
    CHECK ((counted_quantity IS NULL) = (counted_by IS NULL)),
    CHECK ((counted_quantity IS NULL) = (counted_at IS NULL)),
    CHECK ((recount_quantity IS NULL) = (recount_by IS NULL)),
    CHECK ((recount_quantity IS NULL) = (recount_at IS NULL)),
    CHECK (recount_by IS NULL OR counted_by IS NULL OR recount_by != counted_by)
);
CREATE INDEX idx_stocktakes_status ON stocktakes(status);
CREATE INDEX idx_stocktakes_yard ON stocktakes(yard_id, status);
CREATE INDEX idx_stocktake_lines_stocktake ON stocktake_lines(stocktake_id);
CREATE INDEX idx_stocktake_lines_location ON stocktake_lines(location_id);
CREATE INDEX idx_stocktake_lines_component ON stocktake_lines(component_id);
"""
