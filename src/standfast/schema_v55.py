"""Migration 55: design load checks (leg bearing, ties, wind).

A load check snapshots its inputs and derived figures so the
report document is stable and auditable. Decimal quantities are
stored as exact text, never floats. These are estimating-aid
checks with stated assumptions -- not structural certification --
and the disclaimer travels with every result and document.
"""

MIGRATION_55 = """
CREATE TABLE load_checks (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    design_id INTEGER REFERENCES designs(id),
    total_load_kg TEXT NOT NULL,
    leg_count INTEGER NOT NULL CHECK (leg_count > 0),
    ground_bearing_kpa TEXT NOT NULL,
    proposed_spreader_side_mm INTEGER
        CHECK (proposed_spreader_side_mm IS NULL
               OR proposed_spreader_side_mm > 0),
    tie_duty_class TEXT NOT NULL
        CHECK (tie_duty_class IN ('light', 'medium', 'heavy')),
    tie_count INTEGER NOT NULL CHECK (tie_count >= 0),
    facade_area_m2 TEXT NOT NULL,
    wind_speed_ms TEXT NOT NULL,
    solidity_bp INTEGER NOT NULL CHECK (solidity_bp BETWEEN 0 AND 10000),
    leg_load_kg TEXT NOT NULL,
    leg_load_kn TEXT NOT NULL,
    required_spreader_area_m2 TEXT NOT NULL,
    required_spreader_side_mm INTEGER NOT NULL
        CHECK (required_spreader_side_mm > 0),
    bearing_pressure_kpa TEXT NOT NULL,
    utilisation_bp INTEGER NOT NULL CHECK (utilisation_bp >= 0),
    bearing_pass INTEGER NOT NULL CHECK (bearing_pass IN (0, 1)),
    wind_pressure_pa TEXT NOT NULL,
    wind_force_kn TEXT NOT NULL,
    tie_allowable_kn TEXT NOT NULL,
    required_ties INTEGER NOT NULL CHECK (required_ties >= 0),
    tie_pass INTEGER NOT NULL CHECK (tie_pass IN (0, 1)),
    overall_pass INTEGER NOT NULL CHECK (overall_pass IN (0, 1)),
    checked_by TEXT NOT NULL,
    checked_on TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (overall_pass = (bearing_pass AND tie_pass))
);
CREATE INDEX idx_load_checks_design ON load_checks(design_id, checked_on);
"""
