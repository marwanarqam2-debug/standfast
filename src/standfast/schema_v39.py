"""Migration 39: vehicle inspections, defects, driver licences.

A daily vehicle inspection records checklist defects by severity.
An open critical defect takes the vehicle out of service -- derived
from the defect rows, never a flag someone forgets to clear -- and
scheduling refuses it until every critical defect is rectified.
Defects can link to the maintenance schedule that will fix them.
Driver licences are recorded per crew member with category and
expiry; once a member has any licence on record, driving a vehicle
whose kind needs a category they do not hold (or that has expired)
is refused. Members with no licence record are grandfathered and
listed in the licence report instead of silently blocked.
"""

from __future__ import annotations

MIGRATION_39 = """
CREATE TABLE vehicle_inspections (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
    inspected_on TEXT NOT NULL,
    inspector TEXT NOT NULL,
    odometer_km INTEGER CHECK (odometer_km IS NULL OR odometer_km >= 0),
    result TEXT NOT NULL CHECK (result IN ('pass', 'fail')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_vehicle_inspections_vehicle
    ON vehicle_inspections(vehicle_id, inspected_on, id);
CREATE TABLE vehicle_defects (
    id INTEGER PRIMARY KEY,
    inspection_id INTEGER NOT NULL REFERENCES vehicle_inspections(id),
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
    item TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('minor', 'major', 'critical')),
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'rectified')),
    maintenance_schedule_id INTEGER REFERENCES maintenance_schedules(id),
    rectified_on TEXT,
    rectified_by TEXT,
    rectification_notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'rectified') = (rectified_on IS NOT NULL))
);
CREATE INDEX idx_vehicle_defects_vehicle
    ON vehicle_defects(vehicle_id, status, severity);
CREATE TABLE driver_licences (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    category TEXT NOT NULL CHECK (category IN ('B', 'BE', 'C1', 'C', 'CE', 'D1', 'D')),
    licence_number TEXT NOT NULL,
    issued_on TEXT NOT NULL,
    expires_on TEXT NOT NULL CHECK (expires_on >= issued_on),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'revoked')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_by TEXT,
    revoked_at TEXT,
    revoke_reason TEXT,
    CHECK ((status = 'revoked') = (revoked_at IS NOT NULL))
);
CREATE UNIQUE INDEX idx_driver_licences_active
    ON driver_licences(member_id, category) WHERE status = 'active';
CREATE INDEX idx_driver_licences_expiry ON driver_licences(status, expires_on);
"""
