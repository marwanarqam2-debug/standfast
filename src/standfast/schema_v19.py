"""Migration 19: cross-hire orders and cross-hired availability.

Cross-hire is kit hired in from another firm to cover a shortage.
Those units are not owned: ``stock_total`` never moves, and the
availability view gains a distinct ``cross_hired`` column so every
reader can tell owned serviceable stock from borrowed stock while
``available`` (what can be promised to a hire) counts both.

The view is rebuilt, not edited in place in migration 2: shipped
migrations are history.
"""

from __future__ import annotations

MIGRATION_19 = """
CREATE TABLE cross_hire_orders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    supplier_name TEXT NOT NULL,
    supplier_reference TEXT,
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    received_quantity INTEGER NOT NULL DEFAULT 0
        CHECK (received_quantity >= 0 AND received_quantity <= quantity),
    returned_quantity INTEGER NOT NULL DEFAULT 0
        CHECK (returned_quantity >= 0),
    written_off_quantity INTEGER NOT NULL DEFAULT 0
        CHECK (written_off_quantity >= 0),
    weekly_rate_cents INTEGER NOT NULL CHECK (weekly_rate_cents >= 0),
    hire_id INTEGER REFERENCES hires(id),
    period_from TEXT NOT NULL,
    period_to TEXT NOT NULL CHECK (period_to >= period_from),
    status TEXT NOT NULL DEFAULT 'ordered'
        CHECK (status IN ('ordered', 'part_received', 'received',
                          'part_returned', 'returned', 'cancelled')),
    received_on TEXT,
    returned_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (returned_quantity + written_off_quantity <= received_quantity),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL),
    CHECK (status != 'returned'
           OR returned_quantity + written_off_quantity = received_quantity)
);
CREATE INDEX idx_cross_hire_component
    ON cross_hire_orders(component_id, status);
CREATE INDEX idx_cross_hire_hire ON cross_hire_orders(hire_id);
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
    c.stock_total - c.stock_damaged - c.stock_lost - COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0) AS owned_available,
    c.stock_total - c.stock_damaged - c.stock_lost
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
    ), 0) AS available
FROM components c;
"""
