"""Migration 60: component lifecycle events and expected life.

Stock pools say how many units exist today; they say nothing about
how old the fleet is. Lifecycle events are the dated history --
acquired, commissioned, refurbished, retired -- recorded per
component line in quantities, because scaffold kit is bought and
scrapped by the hundred, not serialised one by one (tagged units
cover the serialised subset). Events are history, not stock
movements: recording an acquisition does not raise ``stock_total``
(purchasing receipts and stock adjustments own that), and retiring
units here does not write stock off. The two records are reconciled
in reports, never silently merged.

``expected_life_years`` is the yard's own planning assumption per
component line; zero means unrecorded, and unrecorded lines are
excluded from age and replacement forecasts rather than assumed.
"""

MIGRATION_60 = """
ALTER TABLE components ADD COLUMN expected_life_years INTEGER
    NOT NULL DEFAULT 0 CHECK (expected_life_years BETWEEN 0 AND 100);
CREATE TABLE component_lifecycle_events (
    id INTEGER PRIMARY KEY,
    component_id INTEGER NOT NULL REFERENCES components(id),
    kind TEXT NOT NULL
        CHECK (kind IN ('acquired', 'commissioned', 'refurbished', 'retired')),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    occurred_on TEXT NOT NULL,
    unit_cost_cents INTEGER
        CHECK (unit_cost_cents IS NULL OR unit_cost_cents >= 0),
    supplier_name TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_lifecycle_component
    ON component_lifecycle_events(component_id, occurred_on, id);
CREATE INDEX idx_lifecycle_kind
    ON component_lifecycle_events(kind, occurred_on);
"""
