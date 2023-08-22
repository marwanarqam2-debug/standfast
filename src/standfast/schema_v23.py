"""Migration 23: kits (bundles) and where they were applied.

A kit is a named bundle of components in fixed quantities -- a
standard 6 m tower, a loading-bay set -- priced with one discount
basis-point rate off the resolved component rates. Applying a kit to
a hire or quote explodes it into ordinary component lines, so stock,
billing and returns never need kit-specific arithmetic; the
application rows remember that those lines arrived as a kit, which is
what return-completeness checks compare against.

Kits are retired, never deleted, once defined: applications keep
pointing at them and history stays readable.
"""

from __future__ import annotations

MIGRATION_23 = """
CREATE TABLE kits (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT,
    discount_bp INTEGER NOT NULL DEFAULT 0
        CHECK (discount_bp BETWEEN 0 AND 10000),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'retired')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_by TEXT,
    updated_at TEXT
);
CREATE TABLE kit_items (
    id INTEGER PRIMARY KEY,
    kit_id INTEGER NOT NULL REFERENCES kits(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (kit_id, component_id)
);
CREATE INDEX idx_kit_items_kit ON kit_items(kit_id);
CREATE TABLE hire_kit_applications (
    id INTEGER PRIMARY KEY,
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    kit_id INTEGER NOT NULL REFERENCES kits(id),
    kit_quantity INTEGER NOT NULL CHECK (kit_quantity > 0),
    discount_bp INTEGER NOT NULL CHECK (discount_bp BETWEEN 0 AND 10000),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_hire_kit_applications_hire ON hire_kit_applications(hire_id);
CREATE TABLE quote_kit_applications (
    id INTEGER PRIMARY KEY,
    quote_id INTEGER NOT NULL REFERENCES quotes(id),
    kit_id INTEGER NOT NULL REFERENCES kits(id),
    kit_quantity INTEGER NOT NULL CHECK (kit_quantity > 0),
    discount_bp INTEGER NOT NULL CHECK (discount_bp BETWEEN 0 AND 10000),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_quote_kit_applications_quote ON quote_kit_applications(quote_id);
"""
