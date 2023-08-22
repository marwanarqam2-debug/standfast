"""Migration 24: tagged units and scan events.

Most scaffolding stock is pooled by quantity; high-value items (a
hoist, a stair unit, a loading-bay gate) also carry a serial and a
barcode/RFID code so one physical unit can be followed. A tagged
unit is a named subset of its component pool, never extra stock:
registering a tag does not change ``stock_total``, and the service
layer refuses tags that would exceed the pool they name. Scan events
are the unit's diary -- out, in, inspection, damage, lost, found,
retire -- each with the actor who scanned it.
"""

from __future__ import annotations

MIGRATION_24 = """
CREATE TABLE tagged_units (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    serial TEXT UNIQUE,
    component_id INTEGER NOT NULL REFERENCES components(id),
    status TEXT NOT NULL DEFAULT 'in_yard'
        CHECK (status IN ('in_yard', 'on_hire', 'damaged', 'lost', 'retired')),
    yard_location_id INTEGER REFERENCES yard_locations(id),
    hire_id INTEGER REFERENCES hires(id),
    last_scanned_at TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_by TEXT,
    updated_at TEXT,
    CHECK (status != 'on_hire' OR hire_id IS NOT NULL),
    CHECK (status = 'on_hire' OR hire_id IS NULL)
);
CREATE INDEX idx_tagged_units_component ON tagged_units(component_id, status);
CREATE INDEX idx_tagged_units_hire ON tagged_units(hire_id, status);
CREATE TABLE scan_events (
    id INTEGER PRIMARY KEY,
    tagged_unit_id INTEGER NOT NULL REFERENCES tagged_units(id),
    event TEXT NOT NULL
        CHECK (event IN ('register', 'out', 'in', 'inspection', 'damage',
                         'lost', 'found', 'retire')),
    hire_id INTEGER REFERENCES hires(id),
    yard_location_id INTEGER REFERENCES yard_locations(id),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (event != 'out' OR hire_id IS NOT NULL)
);
CREATE INDEX idx_scan_events_unit ON scan_events(tagged_unit_id, id);
"""
