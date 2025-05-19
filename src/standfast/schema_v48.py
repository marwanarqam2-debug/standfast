"""Migration 48: weather planning records.

Weather is entered by hand -- there is no external forecast feed,
and pretending otherwise would make the record look more certain
than it is. A record is either an observation (what happened) or
a forecast (what is expected) for one date, optionally for one
site; a null site is the general/yard record that applies where
no site record exists. Recording a newer record for the same
kind, date and site supersedes the old one, which stays in the
table: the history of what was expected, and when it changed,
is part of the planning record.
"""

from __future__ import annotations

MIGRATION_48 = """
CREATE TABLE weather_records (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('observation', 'forecast')),
    site_id INTEGER REFERENCES sites(id),
    valid_date TEXT NOT NULL,
    condition TEXT NOT NULL
        CHECK (condition IN ('clear', 'cloud', 'rain', 'snow', 'fog',
                             'frost', 'heat', 'storm')),
    wind_kmh INTEGER NOT NULL CHECK (wind_kmh BETWEEN 0 AND 300),
    gust_kmh INTEGER NOT NULL CHECK (gust_kmh BETWEEN 0 AND 400),
    rain_mm INTEGER NOT NULL DEFAULT 0 CHECK (rain_mm BETWEEN 0 AND 500),
    temperature_c INTEGER CHECK (temperature_c BETWEEN -50 AND 60),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'superseded')),
    source TEXT NOT NULL DEFAULT 'manual',
    notes TEXT,
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (gust_kmh >= wind_kmh)
);
CREATE UNIQUE INDEX idx_weather_active_site
    ON weather_records(kind, valid_date, site_id)
    WHERE status = 'active' AND site_id IS NOT NULL;
CREATE UNIQUE INDEX idx_weather_active_general
    ON weather_records(kind, valid_date)
    WHERE status = 'active' AND site_id IS NULL;
CREATE INDEX idx_weather_date ON weather_records(valid_date, kind, status);
"""
