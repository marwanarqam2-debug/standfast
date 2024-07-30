"""Migration 38: component test regimes, batch tests, quarantine pool.

Components that carry load or protect people are tested on an
interval: a regime states the test kind, the method and how often,
for one component or for a whole category. A batch test record is
one testing session over a quantity of units drawn from one pool
(serviceable stock in the yard, or the quarantine pool on retest):
passed units stay or return, failed units move into quarantine
atomically with the record, so the pools and the certificate can
never disagree. Quarantined units are owned but not available --
the availability view subtracts the new ``stock_quarantined`` pool
exactly like damaged and lost.
"""

from __future__ import annotations

MIGRATION_38 = """
ALTER TABLE components ADD COLUMN stock_quarantined INTEGER NOT NULL DEFAULT 0
    CHECK (stock_quarantined >= 0);
CREATE TABLE test_regimes (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    component_id INTEGER REFERENCES components(id),
    category TEXT CHECK (category IS NULL OR category IN
        ('tube', 'coupler', 'board', 'fitting', 'ladder', 'access',
         'protection', 'other')),
    kind TEXT NOT NULL
        CHECK (kind IN ('visual', 'dimensional', 'load', 'proof',
                        'torque', 'electrical', 'other')),
    method TEXT NOT NULL,
    interval_days INTEGER NOT NULL CHECK (interval_days BETWEEN 1 AND 3650),
    sample_bp INTEGER NOT NULL DEFAULT 10000
        CHECK (sample_bp BETWEEN 1 AND 10000),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'retired')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    retired_by TEXT,
    retired_at TEXT,
    CHECK ((component_id IS NULL) != (category IS NULL)),
    CHECK ((status = 'retired') = (retired_at IS NOT NULL))
);
CREATE UNIQUE INDEX idx_test_regimes_component_kind
    ON test_regimes(component_id, kind)
    WHERE component_id IS NOT NULL AND status = 'active';
CREATE UNIQUE INDEX idx_test_regimes_category_kind
    ON test_regimes(category, kind)
    WHERE category IS NOT NULL AND status = 'active';
CREATE TABLE component_tests (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    component_id INTEGER NOT NULL REFERENCES components(id),
    regime_id INTEGER REFERENCES test_regimes(id),
    kind TEXT NOT NULL
        CHECK (kind IN ('visual', 'dimensional', 'load', 'proof',
                        'torque', 'electrical', 'other')),
    method TEXT NOT NULL,
    tested_on TEXT NOT NULL,
    source_pool TEXT NOT NULL DEFAULT 'serviceable'
        CHECK (source_pool IN ('serviceable', 'quarantine')),
    quantity_tested INTEGER NOT NULL CHECK (quantity_tested > 0),
    quantity_passed INTEGER NOT NULL CHECK (quantity_passed >= 0),
    quantity_failed INTEGER NOT NULL CHECK (quantity_failed >= 0),
    tester TEXT NOT NULL,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (quantity_passed + quantity_failed = quantity_tested)
);
CREATE INDEX idx_component_tests_component
    ON component_tests(component_id, tested_on, id);
DROP VIEW component_availability;
CREATE VIEW component_availability AS
SELECT c.*,
    COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0) AS committed,
    COALESCE((
        SELECT SUM(x.received_quantity - x.returned_quantity
                   - x.written_off_quantity)
        FROM cross_hire_orders x
        WHERE x.component_id = c.id
          AND x.status IN ('part_received', 'received', 'part_returned')
    ), 0) AS cross_hired,
    COALESCE((
        SELECT SUM(l.quantity)
        FROM hp_lines l
        JOIN hp_agreements a ON a.id = l.agreement_id
        WHERE l.component_id = c.id
          AND a.status IN ('active', 'defaulted')
    ), 0) AS hp_committed,
    c.stock_total - c.stock_damaged - c.stock_lost - c.stock_quarantined
    - COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0) - COALESCE((
        SELECT SUM(l.quantity)
        FROM hp_lines l
        JOIN hp_agreements a ON a.id = l.agreement_id
        WHERE l.component_id = c.id
          AND a.status IN ('active', 'defaulted')
    ), 0) AS owned_available,
    c.stock_total - c.stock_damaged - c.stock_lost - c.stock_quarantined
    + COALESCE((
        SELECT SUM(x.received_quantity - x.returned_quantity
                   - x.written_off_quantity)
        FROM cross_hire_orders x
        WHERE x.component_id = c.id
          AND x.status IN ('part_received', 'received', 'part_returned')
    ), 0)
    - COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0) - COALESCE((
        SELECT SUM(l.quantity)
        FROM hp_lines l
        JOIN hp_agreements a ON a.id = l.agreement_id
        WHERE l.component_id = c.id
          AND a.status IN ('active', 'defaulted')
    ), 0) AS available
FROM components c;
"""
