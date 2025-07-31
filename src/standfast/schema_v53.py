"""Migration 53: multi-site programmes with dependent phases.

A programme groups one customer's phases across sites. Each phase
carries a planned start and a positive duration; the planned end
is derived (start + duration - 1) by the service and stored so
reports stay set-based. Dependencies form a DAG enforced by the
service (cycle refusal on insert); the schema only forbids a
phase depending on itself and duplicate edges. Phase links to a
hire or job are optional and validated for customer coherence by
the service. Status coherence (completed carries a completion
date, cancelled carries a reason) is encoded in CHECKs.
"""

MIGRATION_53 = """
CREATE TABLE programmes (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'completed', 'cancelled')),
    starts_on TEXT NOT NULL,
    target_end_on TEXT NOT NULL CHECK (target_end_on >= starts_on),
    completed_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'completed') = (completed_on IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL))
);
CREATE TABLE programme_phases (
    id INTEGER PRIMARY KEY,
    programme_id INTEGER NOT NULL REFERENCES programmes(id),
    name TEXT NOT NULL,
    site_id INTEGER REFERENCES sites(id),
    planned_start_on TEXT NOT NULL,
    duration_days INTEGER NOT NULL CHECK (duration_days > 0),
    planned_end_on TEXT NOT NULL CHECK (planned_end_on >= planned_start_on),
    actual_start_on TEXT,
    actual_end_on TEXT,
    status TEXT NOT NULL DEFAULT 'planned'
        CHECK (status IN ('planned', 'in_progress', 'completed', 'cancelled')),
    hire_id INTEGER REFERENCES hires(id),
    job_id INTEGER REFERENCES jobs(id),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'completed') = (actual_end_on IS NOT NULL)),
    CHECK (actual_end_on IS NULL OR actual_start_on IS NOT NULL),
    CHECK (actual_end_on IS NULL OR actual_end_on >= actual_start_on)
);
CREATE TABLE programme_phase_dependencies (
    phase_id INTEGER NOT NULL REFERENCES programme_phases(id),
    depends_on_phase_id INTEGER NOT NULL REFERENCES programme_phases(id),
    lag_days INTEGER NOT NULL DEFAULT 0 CHECK (lag_days >= 0),
    PRIMARY KEY (phase_id, depends_on_phase_id),
    CHECK (phase_id != depends_on_phase_id)
);
CREATE INDEX idx_programmes_customer ON programmes(customer_id, status);
CREATE INDEX idx_programme_phases_programme ON programme_phases(programme_id, status);
CREATE INDEX idx_programme_deps_depends ON programme_phase_dependencies(depends_on_phase_id);
"""
