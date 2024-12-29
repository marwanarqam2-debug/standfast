"""Migration 43: inspection checklists.

The statutory inspection records a result and free-text defects.
A checklist makes the inspection repeatable: a template of items
with severities, one result per item on the day, photo references
as paths only (the file itself stays wherever the yard keeps
evidence; Standfast records where it is, never a copy), and --
on completion -- the ordinary inspection row plus one defect per
failed item, so every existing guard (open critical defects block
closing a hire) keeps working unchanged.
"""

from __future__ import annotations

MIGRATION_43 = """
CREATE TABLE checklist_templates (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'retired')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    retired_by TEXT,
    retired_at TEXT,
    CHECK ((status = 'retired') = (retired_at IS NOT NULL))
);
CREATE TABLE checklist_items (
    id INTEGER PRIMARY KEY,
    template_id INTEGER NOT NULL REFERENCES checklist_templates(id),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    prompt TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'major'
        CHECK (severity IN ('minor', 'major', 'critical')),
    guidance TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (template_id, sequence)
);
CREATE TABLE checklist_inspections (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    template_id INTEGER NOT NULL REFERENCES checklist_templates(id),
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    status TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'completed', 'abandoned')),
    inspector TEXT NOT NULL,
    started_on TEXT NOT NULL,
    completed_on TEXT,
    inspection_id INTEGER REFERENCES inspections(id),
    result TEXT CHECK (result IN ('pass', 'fail', 'advisory')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'completed') = (completed_on IS NOT NULL)),
    CHECK ((status = 'completed') = (inspection_id IS NOT NULL)),
    CHECK ((status = 'completed') = (result IS NOT NULL))
);
CREATE TABLE checklist_results (
    id INTEGER PRIMARY KEY,
    checklist_inspection_id INTEGER NOT NULL
        REFERENCES checklist_inspections(id),
    item_id INTEGER NOT NULL REFERENCES checklist_items(id),
    outcome TEXT NOT NULL CHECK (outcome IN ('pass', 'fail', 'na')),
    photo_path TEXT,
    notes TEXT,
    defect_id INTEGER REFERENCES inspection_defects(id),
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    UNIQUE (checklist_inspection_id, item_id)
);
CREATE INDEX idx_checklist_items_template
    ON checklist_items(template_id, sequence);
CREATE INDEX idx_checklist_inspections_hire
    ON checklist_inspections(hire_id, status);
CREATE INDEX idx_checklist_results_inspection
    ON checklist_results(checklist_inspection_id, outcome);
"""
