"""Migration 16: saved designs with revisions and traceability.

A design is a computed take-off worth keeping: the spec that was
asked for and the result that was quoted from, stored together so a
quote can be audited against the exact numbers behind it. Revising
a design creates a new row at the next revision and supersedes the
old one -- history is never edited in place. Quotes and hires gain
a ``design_id`` so the chain design -> quote -> hire is traceable
in both directions.
"""

from __future__ import annotations

MIGRATION_16 = """
CREATE TABLE designs (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL
        CHECK (kind IN ('facade', 'birdcage', 'stair_tower',
                        'loading_bay', 'cantilever', 'chimney_saddle')),
    spec_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'final', 'superseded')),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    parent_design_id INTEGER REFERENCES designs(id),
    customer_id INTEGER REFERENCES customers(id),
    site_id INTEGER REFERENCES sites(id),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finalised_by TEXT,
    finalised_at TEXT,
    CHECK ((status = 'final') = (finalised_at IS NOT NULL)),
    CHECK (parent_design_id IS NULL OR revision > 1)
);
CREATE INDEX idx_designs_status ON designs(status, kind);
CREATE INDEX idx_designs_parent ON designs(parent_design_id);
CREATE INDEX idx_designs_customer ON designs(customer_id);
ALTER TABLE quotes ADD COLUMN design_id INTEGER REFERENCES designs(id);
ALTER TABLE hires ADD COLUMN design_id INTEGER REFERENCES designs(id);
CREATE INDEX idx_quotes_design ON quotes(design_id);
CREATE INDEX idx_hires_design ON hires(design_id);
"""
