"""Migration 11: pricing rules and component volume.

Price lists are named, dated rate cards. A customer may be assigned
one list plus a tier label and a discount in basis points; duration
discounts reward longer hires by whole-week thresholds. Rates are
always snapshotted onto hire/quote lines at add time (see
:mod:`standfast.pricing`), so editing a list never reprices an offer
already made -- the history table records every rate change instead.

``components.volume_litres`` is whole litres per unit, 0 meaning
unrecorded (the same honest-unknown convention as weight). Vehicle
volume already exists from migration 6; this completes the pair so
load planning can check both constraints.
"""

from __future__ import annotations

MIGRATION_11 = """
CREATE TABLE price_lists (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'archived')),
    valid_from TEXT,
    valid_to TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (valid_from IS NULL OR valid_to IS NULL OR valid_to >= valid_from)
);
CREATE TABLE price_list_items (
    id INTEGER PRIMARY KEY,
    price_list_id INTEGER NOT NULL REFERENCES price_lists(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    weekly_rate_cents INTEGER NOT NULL CHECK (weekly_rate_cents >= 0),
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (price_list_id, component_id)
);
CREATE TABLE duration_discounts (
    id INTEGER PRIMARY KEY,
    min_weeks INTEGER NOT NULL UNIQUE CHECK (min_weeks > 0),
    discount_basis_points INTEGER NOT NULL
        CHECK (discount_basis_points BETWEEN 0 AND 10000),
    label TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE price_change_history (
    id INTEGER PRIMARY KEY,
    price_list_id INTEGER REFERENCES price_lists(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    old_rate_cents INTEGER CHECK (old_rate_cents IS NULL OR old_rate_cents >= 0),
    new_rate_cents INTEGER CHECK (new_rate_cents IS NULL OR new_rate_cents >= 0),
    reason TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    changed_at TEXT NOT NULL
);
ALTER TABLE customers ADD COLUMN pricing_tier TEXT;
ALTER TABLE customers ADD COLUMN discount_basis_points INTEGER NOT NULL
    DEFAULT 0 CHECK (discount_basis_points BETWEEN 0 AND 10000);
ALTER TABLE customers ADD COLUMN price_list_id INTEGER REFERENCES price_lists(id);
ALTER TABLE components ADD COLUMN volume_litres INTEGER NOT NULL
    DEFAULT 0 CHECK (volume_litres >= 0);
CREATE INDEX idx_price_list_items_list ON price_list_items(price_list_id);
CREATE INDEX idx_price_list_items_component ON price_list_items(component_id);
CREATE INDEX idx_price_history_component ON price_change_history(component_id, id);
CREATE INDEX idx_customers_price_list ON customers(price_list_id);
"""
