"""Migration 45: scaffold tags (green/amber/red).

A tag is the physical card hung on an erected scaffold: one row
per tagged structure on a hire, with its current colour derived
from inspections and open defects. Every assessment appends a
history row, so the colour a scaffold carried on a given day is
never rewritten. A red tag means do not use: starting a job on
that hire is refused while any active tag is red.
"""

from __future__ import annotations

MIGRATION_45 = """
CREATE TABLE scaffold_tags (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    site_id INTEGER REFERENCES sites(id),
    label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'retired')),
    current_kind TEXT NOT NULL
        CHECK (current_kind IN ('green', 'amber', 'red')),
    current_reason TEXT NOT NULL,
    issued_on TEXT NOT NULL,
    issued_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    retired_on TEXT,
    retired_by TEXT,
    retire_reason TEXT,
    CHECK ((status = 'retired') = (retired_on IS NOT NULL)),
    CHECK ((status = 'retired') = (retired_by IS NOT NULL))
);
CREATE UNIQUE INDEX idx_scaffold_tags_active_label
    ON scaffold_tags(hire_id, label) WHERE status = 'active';
CREATE TABLE scaffold_tag_history (
    id INTEGER PRIMARY KEY,
    tag_id INTEGER NOT NULL REFERENCES scaffold_tags(id),
    kind TEXT NOT NULL CHECK (kind IN ('green', 'amber', 'red')),
    reason TEXT NOT NULL,
    assessed_on TEXT NOT NULL,
    assessed_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_scaffold_tags_hire
    ON scaffold_tags(hire_id, status, current_kind);
CREATE INDEX idx_scaffold_tag_history_tag
    ON scaffold_tag_history(tag_id, assessed_on, id);
"""
