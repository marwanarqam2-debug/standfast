"""Migration 65: design library templates and their uses.

A template freezes the spec of a finalised saved design under a
library name. Instantiating it merges stated parameter overrides
into that spec and saves a brand-new draft design -- the template
itself never changes, and every use is recorded with the exact
overrides applied, so a design in the yard can be traced back to
the library entry and the changes made for that job. Archiving a
template stops new uses without touching designs already made.
"""

MIGRATION_65 = """
CREATE TABLE design_templates (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    source_design_id INTEGER NOT NULL REFERENCES designs(id),
    kind TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'archived')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    archived_by TEXT,
    archived_at TEXT,
    CHECK ((status = 'archived') = (archived_by IS NOT NULL))
);
CREATE INDEX idx_design_templates_kind
    ON design_templates(kind, status, id);
CREATE TABLE design_template_uses (
    id INTEGER PRIMARY KEY,
    template_id INTEGER NOT NULL REFERENCES design_templates(id),
    design_id INTEGER NOT NULL REFERENCES designs(id),
    overrides_json TEXT NOT NULL,
    used_by TEXT NOT NULL,
    used_at TEXT NOT NULL
);
CREATE INDEX idx_design_template_uses_template
    ON design_template_uses(template_id, used_at, id);
"""
