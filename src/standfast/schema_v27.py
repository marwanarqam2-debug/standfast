"""Migration 27: waste streams and consignments.

Waste leaving a yard is a regulated movement: what stream, how much,
who carried it, where it went, under which transfer note. Streams
are operator-defined (timber offcuts, scrap steel, contaminated
soil) with hazardous and recyclable flags; consignments freeze the
carrier/destination/weight at movement time. A consignment can link
the incident that produced the waste (a spill cleanup, storm
damage) so environmental cost traces back to its cause.

Weights are grams, exact like component weights; the CLI accepts
kilograms with up to three decimals and refuses finer input rather
than rounding a weighbridge ticket.
"""

from __future__ import annotations

MIGRATION_27 = """
CREATE TABLE waste_streams (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL
        CHECK (category IN ('timber', 'metal', 'plastic', 'cardboard',
                            'general', 'hazardous', 'liquid', 'electrical',
                            'soil', 'other')),
    hazardous INTEGER NOT NULL DEFAULT 0 CHECK (hazardous IN (0, 1)),
    recyclable INTEGER NOT NULL DEFAULT 0 CHECK (recyclable IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE waste_consignments (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    stream_id INTEGER NOT NULL REFERENCES waste_streams(id),
    yard_id INTEGER REFERENCES yards(id),
    incident_id INTEGER REFERENCES incidents(id),
    carrier_name TEXT NOT NULL,
    carrier_licence TEXT,
    destination TEXT NOT NULL,
    destination_type TEXT NOT NULL
        CHECK (destination_type IN ('recycling', 'reuse', 'landfill',
                                    'incineration', 'treatment', 'transfer')),
    weight_grams INTEGER NOT NULL CHECK (weight_grams > 0),
    consigned_on TEXT NOT NULL,
    transfer_note_ref TEXT,
    cost_cents INTEGER NOT NULL DEFAULT 0 CHECK (cost_cents >= 0),
    status TEXT NOT NULL DEFAULT 'recorded' CHECK (status IN ('recorded', 'void')),
    void_reason TEXT,
    voided_on TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'void') = (voided_on IS NOT NULL)),
    CHECK (status != 'void' OR void_reason IS NOT NULL)
);
CREATE INDEX idx_waste_consignments_stream
    ON waste_consignments(stream_id, consigned_on);
CREATE INDEX idx_waste_consignments_date ON waste_consignments(consigned_on);
"""
