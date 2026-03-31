"""Migration 64: vehicle telematics pings, imported by hand.

No external service is contacted and nothing polls a tracker: a
person exports pings from whatever box the yard already owns and
imports the CSV, or records one by hand. Coordinates are stored
as integer microdegrees and speed as tenths of a km/h, so the
stored record is exact and plausibility arithmetic does not
depend on float formatting. A ping is evidence about where a
vehicle was; it never moves stock, jobs or the odometer by
itself.
"""

MIGRATION_64 = """
CREATE TABLE vehicle_pings (
    id INTEGER PRIMARY KEY,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
    recorded_at TEXT NOT NULL,
    odometer_km INTEGER NOT NULL CHECK (odometer_km >= 0),
    latitude_e6 INTEGER NOT NULL
        CHECK (latitude_e6 BETWEEN -90000000 AND 90000000),
    longitude_e6 INTEGER NOT NULL
        CHECK (longitude_e6 BETWEEN -180000000 AND 180000000),
    speed_kmh_x10 INTEGER CHECK (speed_kmh_x10 IS NULL OR speed_kmh_x10 >= 0),
    ignition INTEGER CHECK (ignition IS NULL OR ignition IN (0, 1)),
    source TEXT NOT NULL DEFAULT 'manual'
        CHECK (source IN ('manual', 'csv')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (vehicle_id, recorded_at, odometer_km)
);
CREATE INDEX idx_vehicle_pings_vehicle
    ON vehicle_pings(vehicle_id, recorded_at, id);
"""
