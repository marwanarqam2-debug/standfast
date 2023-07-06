"""Migration 20: dispatch planning and site operations.

Grid coordinates are metres east/north of an operator-chosen origin
recorded on yards and sites. They are an estimating grid, not
geodesy: route distances are straight-line estimates for ordering
stops and comparing plans, never a promise about road distance.
"""

from __future__ import annotations

MIGRATION_20 = """
ALTER TABLE sites ADD COLUMN grid_x_metres INTEGER;
ALTER TABLE sites ADD COLUMN grid_y_metres INTEGER;
ALTER TABLE yards ADD COLUMN grid_x_metres INTEGER;
ALTER TABLE yards ADD COLUMN grid_y_metres INTEGER;
CREATE TABLE route_plans (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    plan_date TEXT NOT NULL,
    yard_id INTEGER NOT NULL REFERENCES yards(id),
    vehicle_id INTEGER REFERENCES vehicles(id),
    driver_member_id INTEGER REFERENCES crew_members(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'confirmed', 'completed', 'cancelled')),
    start_time TEXT NOT NULL DEFAULT '07:00',
    total_distance_metres INTEGER NOT NULL DEFAULT 0
        CHECK (total_distance_metres >= 0),
    estimated_drive_minutes INTEGER NOT NULL DEFAULT 0
        CHECK (estimated_drive_minutes >= 0),
    estimated_service_minutes INTEGER NOT NULL DEFAULT 0
        CHECK (estimated_service_minutes >= 0),
    cancel_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
CREATE INDEX idx_route_plans_date ON route_plans(plan_date, status);
CREATE TABLE route_stops (
    id INTEGER PRIMARY KEY,
    route_plan_id INTEGER NOT NULL REFERENCES route_plans(id),
    delivery_id INTEGER NOT NULL UNIQUE REFERENCES deliveries(id),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    distance_from_previous_metres INTEGER NOT NULL
        CHECK (distance_from_previous_metres >= 0),
    estimated_arrival_time TEXT NOT NULL,
    UNIQUE (route_plan_id, sequence)
);
CREATE TABLE fuel_logs (
    id INTEGER PRIMARY KEY,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
    logged_on TEXT NOT NULL,
    odometer_km INTEGER NOT NULL CHECK (odometer_km >= 0),
    litres_millilitres INTEGER NOT NULL CHECK (litres_millilitres > 0),
    cost_cents INTEGER NOT NULL CHECK (cost_cents >= 0),
    full_tank INTEGER NOT NULL DEFAULT 0 CHECK (full_tank IN (0, 1)),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_fuel_logs_vehicle ON fuel_logs(vehicle_id, logged_on, odometer_km);
CREATE TABLE site_inductions (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id),
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    inducted_on TEXT NOT NULL,
    expires_on TEXT NOT NULL CHECK (expires_on >= inducted_on),
    inducted_by TEXT NOT NULL,
    reference TEXT,
    revoked_on TEXT,
    revoke_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((revoked_on IS NULL) = (revoke_reason IS NULL))
);
CREATE INDEX idx_inductions_site ON site_inductions(site_id, member_id, expires_on);
CREATE TABLE site_access_items (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id),
    kind TEXT NOT NULL CHECK (kind IN ('key', 'fob', 'permit', 'pass', 'other')),
    label TEXT NOT NULL,
    reference TEXT,
    holder_member_id INTEGER REFERENCES crew_members(id),
    issued_on TEXT,
    due_back_on TEXT,
    returned_on TEXT,
    lost_on TEXT,
    lost_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (holder_member_id IS NULL OR issued_on IS NOT NULL),
    CHECK (returned_on IS NULL OR issued_on IS NOT NULL),
    CHECK ((lost_on IS NULL) = (lost_reason IS NULL)),
    CHECK (returned_on IS NULL OR lost_on IS NULL)
);
CREATE INDEX idx_access_site ON site_access_items(site_id, holder_member_id);
CREATE TABLE toolbox_talks (
    id INTEGER PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id),
    job_id INTEGER REFERENCES jobs(id),
    held_on TEXT NOT NULL,
    topic TEXT NOT NULL,
    presenter TEXT NOT NULL,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE toolbox_attendees (
    talk_id INTEGER NOT NULL REFERENCES toolbox_talks(id),
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    PRIMARY KEY (talk_id, member_id)
);
CREATE TABLE site_diary_entries (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id),
    hire_id INTEGER REFERENCES hires(id),
    job_id INTEGER REFERENCES jobs(id),
    entry_date TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general'
        CHECK (category IN ('general', 'progress', 'safety', 'access',
                            'weather', 'visitor', 'instruction')),
    entry TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_diary_site ON site_diary_entries(site_id, entry_date);
CREATE TABLE weather_delays (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    delay_date TEXT NOT NULL,
    condition TEXT NOT NULL
        CHECK (condition IN ('rain', 'wind', 'frost', 'snow', 'heat',
                             'lightning', 'other')),
    lost_minutes INTEGER NOT NULL CHECK (lost_minutes > 0 AND lost_minutes <= 1440),
    notes TEXT,
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_weather_job ON weather_delays(job_id, delay_date);
CREATE TABLE snags (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    site_id INTEGER REFERENCES sites(id),
    title TEXT NOT NULL,
    description TEXT,
    severity TEXT NOT NULL DEFAULT 'minor'
        CHECK (severity IN ('minor', 'major', 'critical')),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'in_progress', 'rectified',
                          'verified', 'rejected')),
    raised_by TEXT NOT NULL,
    raised_on TEXT NOT NULL,
    due_on TEXT,
    assigned_to TEXT,
    rectified_by TEXT,
    rectified_on TEXT,
    rectification_notes TEXT,
    verified_by TEXT,
    verified_on TEXT,
    reject_reason TEXT,
    created_at TEXT NOT NULL,
    CHECK (status != 'rectified' OR (rectified_by IS NOT NULL
           AND rectified_on IS NOT NULL)),
    CHECK (status != 'verified' OR (verified_by IS NOT NULL
           AND verified_on IS NOT NULL AND rectified_by IS NOT NULL)),
    CHECK (status != 'rejected' OR reject_reason IS NOT NULL),
    CHECK (verified_by IS NULL OR rectified_by IS NULL
           OR verified_by != rectified_by)
);
CREATE INDEX idx_snags_hire ON snags(hire_id, status);
"""
