"""Migration 28: yard gate movements.

Who and what came through the gate, when, and whether they left:
vehicles (own fleet, carriers, customer collections) and visitors
(inspectors, auditors, customers). A movement opens at entry and
closes at exit; still-open movements are who is on site now, which
is the list that matters in an evacuation and the list that shows
overstays. Movements link the delivery or job they belong to when
there is one, and a visitor's escort/site are recorded so the
induction advisory can be answered from the record.

Times are naive local yard times to the minute
(``YYYY-MM-DDTHH:MM``), stored as text that sorts chronologically.
"""

from __future__ import annotations

MIGRATION_28 = """
CREATE TABLE gate_movements (
    id INTEGER PRIMARY KEY,
    yard_id INTEGER NOT NULL REFERENCES yards(id),
    kind TEXT NOT NULL CHECK (kind IN ('vehicle', 'visitor')),
    subject_name TEXT NOT NULL,
    company TEXT,
    vehicle_id INTEGER REFERENCES vehicles(id),
    member_id INTEGER REFERENCES crew_members(id),
    delivery_id INTEGER REFERENCES deliveries(id),
    job_id INTEGER REFERENCES jobs(id),
    site_id INTEGER REFERENCES sites(id),
    purpose TEXT NOT NULL DEFAULT 'visit'
        CHECK (purpose IN ('delivery', 'collection', 'visit', 'work',
                           'inspection', 'other')),
    host_name TEXT,
    entered_at TEXT NOT NULL,
    exited_at TEXT CHECK (exited_at IS NULL OR exited_at >= entered_at),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (kind != 'visitor' OR vehicle_id IS NULL)
);
CREATE INDEX idx_gate_movements_yard ON gate_movements(yard_id, entered_at);
CREATE INDEX idx_gate_movements_open ON gate_movements(yard_id, exited_at);
"""
