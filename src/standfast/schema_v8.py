"""Migration 8: crew certification, training, permits, RAMS, incidents.

Kept in its own module so :mod:`standfast.migrations` stays readable;
the SQL is append-only history exactly like the earlier migrations.
It adds:

* ``certification_types`` (what a card is and how long it lasts) and
  ``certification_requirements`` (which job kinds and crew roles need
  it). Requirements are data the yard configures -- jurisdictions and
  clients differ -- so the migration seeds the standard types but no
  requirements; eligibility enforcement starts when requirements
  exist (see :mod:`standfast.eligibility`).
* ``crew_certifications``: cards held by crew members. Status is
  derived from the dates; only revocation is stored.
* ``training_records``: courses completed, whether or not they led
  to a certification.
* ``permits`` against a hire, site and/or job, with a stored
  lifecycle (pending, approved, cancelled, revoked); "expired" is
  derived from the expiry date.
* ``risk_assessments`` (RAMS) with ``risk_assessment_hazards`` rows
  scored likelihood x severity before and after controls.
* ``incidents`` with ``corrective_actions``.
* ``jobs.permit_required`` and ``jobs.rams_required`` flags, default
  off, so existing jobs are grandfathered exactly as scheduled.
"""

from __future__ import annotations

MIGRATION_8 = """
ALTER TABLE jobs ADD COLUMN permit_required INTEGER NOT NULL DEFAULT 0
    CHECK (permit_required IN (0, 1));
ALTER TABLE jobs ADD COLUMN rams_required INTEGER NOT NULL DEFAULT 0
    CHECK (rams_required IN (0, 1));
CREATE TABLE certification_types (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    validity_months INTEGER
        CHECK (validity_months IS NULL OR validity_months > 0),
    category TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE certification_requirements (
    id INTEGER PRIMARY KEY,
    certification_type_id INTEGER NOT NULL
        REFERENCES certification_types(id),
    job_kind TEXT
        CHECK (job_kind IS NULL OR job_kind IN
               ('erect', 'dismantle', 'inspect', 'deliver', 'collect',
                'repair')),
    role TEXT
        CHECK (role IS NULL OR role IN
               ('supervisor', 'advanced', 'scaffolder', 'labourer',
                'driver')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (job_kind IS NOT NULL OR role IS NOT NULL)
);
CREATE UNIQUE INDEX idx_cert_requirement_unique
    ON certification_requirements
       (certification_type_id, COALESCE(job_kind, ''), COALESCE(role, ''));
CREATE TABLE crew_certifications (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    certification_type_id INTEGER NOT NULL
        REFERENCES certification_types(id),
    issued_on TEXT NOT NULL,
    expires_on TEXT CHECK (expires_on IS NULL OR expires_on >= issued_on),
    issuer TEXT,
    reference TEXT,
    category TEXT,
    renewed_from_id INTEGER REFERENCES crew_certifications(id),
    revoked_on TEXT CHECK (revoked_on IS NULL OR revoked_on >= issued_on),
    revoke_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((revoked_on IS NULL) = (revoke_reason IS NULL))
);
CREATE TABLE training_records (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    certification_type_id INTEGER REFERENCES certification_types(id),
    title TEXT NOT NULL,
    provider TEXT,
    completed_on TEXT NOT NULL,
    expires_on TEXT CHECK (expires_on IS NULL OR expires_on >= completed_on),
    result TEXT NOT NULL DEFAULT 'attended'
        CHECK (result IN ('pass', 'fail', 'attended')),
    reference TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE permits (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL
        CHECK (kind IN ('working_at_height', 'hot_work', 'lifting',
                        'electrical', 'confined_space', 'excavation',
                        'other')),
    hire_id INTEGER REFERENCES hires(id),
    site_id INTEGER REFERENCES sites(id),
    job_id INTEGER REFERENCES jobs(id),
    external_reference TEXT,
    issued_by TEXT,
    issued_on TEXT NOT NULL,
    expires_on TEXT CHECK (expires_on IS NULL OR expires_on >= issued_on),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'cancelled', 'revoked')),
    approved_by TEXT,
    approved_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (hire_id IS NOT NULL OR site_id IS NOT NULL OR job_id IS NOT NULL),
    CHECK (status != 'approved'
           OR (approved_by IS NOT NULL AND approved_on IS NOT NULL)),
    CHECK (status NOT IN ('cancelled', 'revoked')
           OR cancel_reason IS NOT NULL),
    CHECK (approved_on IS NULL OR approved_on >= issued_on)
);
CREATE TABLE risk_assessments (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    hire_id INTEGER REFERENCES hires(id),
    site_id INTEGER REFERENCES sites(id),
    job_id INTEGER REFERENCES jobs(id),
    assessor TEXT NOT NULL,
    assessed_on TEXT NOT NULL,
    reviewed_on TEXT,
    review_due_on TEXT
        CHECK (review_due_on IS NULL OR review_due_on >= assessed_on),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'approved', 'superseded')),
    approved_by TEXT,
    approved_on TEXT,
    supersedes_id INTEGER REFERENCES risk_assessments(id),
    superseded_by_id INTEGER REFERENCES risk_assessments(id),
    residual_risk_score INTEGER NOT NULL DEFAULT 0
        CHECK (residual_risk_score BETWEEN 0 AND 25),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status != 'approved'
           OR (approved_by IS NOT NULL AND approved_on IS NOT NULL)),
    CHECK (status != 'superseded' OR superseded_by_id IS NOT NULL),
    CHECK (approved_by IS NULL OR approved_by != assessor),
    CHECK (reviewed_on IS NULL OR reviewed_on >= assessed_on)
);
CREATE TABLE risk_assessment_hazards (
    id INTEGER PRIMARY KEY,
    risk_assessment_id INTEGER NOT NULL REFERENCES risk_assessments(id),
    hazard TEXT NOT NULL,
    who_at_risk TEXT,
    likelihood INTEGER NOT NULL CHECK (likelihood BETWEEN 1 AND 5),
    severity INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 5),
    initial_score INTEGER NOT NULL CHECK (initial_score BETWEEN 1 AND 25),
    controls TEXT NOT NULL,
    residual_likelihood INTEGER NOT NULL
        CHECK (residual_likelihood BETWEEN 1 AND 5),
    residual_severity INTEGER NOT NULL
        CHECK (residual_severity BETWEEN 1 AND 5),
    residual_score INTEGER NOT NULL CHECK (residual_score BETWEEN 1 AND 25),
    created_at TEXT NOT NULL,
    CHECK (initial_score = likelihood * severity),
    CHECK (residual_score = residual_likelihood * residual_severity),
    CHECK (residual_score <= initial_score)
);
CREATE TABLE incidents (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    occurred_on TEXT NOT NULL,
    reported_on TEXT NOT NULL CHECK (reported_on >= occurred_on),
    reported_by TEXT NOT NULL,
    severity TEXT NOT NULL
        CHECK (severity IN ('near_miss', 'minor', 'moderate', 'major',
                            'fatal')),
    description TEXT NOT NULL,
    hire_id INTEGER REFERENCES hires(id),
    site_id INTEGER REFERENCES sites(id),
    job_id INTEGER REFERENCES jobs(id),
    injured_member_id INTEGER REFERENCES crew_members(id),
    injured_name TEXT,
    lost_time INTEGER NOT NULL DEFAULT 0 CHECK (lost_time IN (0, 1)),
    lost_days INTEGER NOT NULL DEFAULT 0 CHECK (lost_days >= 0),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'investigating', 'closed')),
    root_cause TEXT,
    closed_on TEXT CHECK (closed_on IS NULL OR closed_on >= occurred_on),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (lost_time = 1 OR lost_days = 0),
    CHECK (severity != 'near_miss'
           OR (injured_member_id IS NULL AND injured_name IS NULL
               AND lost_time = 0)),
    CHECK (status != 'closed'
           OR (closed_on IS NOT NULL AND root_cause IS NOT NULL))
);
CREATE TABLE corrective_actions (
    id INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    description TEXT NOT NULL,
    owner TEXT NOT NULL,
    due_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'done', 'cancelled')),
    completed_on TEXT,
    completed_by TEXT,
    completion_note TEXT,
    cancel_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status != 'done'
           OR (completed_on IS NOT NULL AND completed_by IS NOT NULL)),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
INSERT INTO certification_types
    (code, name, validity_months, category, created_at) VALUES
    ('SCAFFOLDER', 'Scaffolder card', 60, 'competence',
     CURRENT_TIMESTAMP),
    ('ADVANCED_SCAFFOLDER', 'Advanced scaffolder card', 60, 'competence',
     CURRENT_TIMESTAMP),
    ('WORKING_AT_HEIGHT', 'Working at height', 36, 'safety',
     CURRENT_TIMESTAMP),
    ('SCAFFOLD_INSPECTOR', 'Scaffold inspector', 60, 'competence',
     CURRENT_TIMESTAMP),
    ('DRIVING_LICENCE', 'Driving licence', 120, 'driving',
     CURRENT_TIMESTAMP),
    ('FIRST_AID', 'First aid at work', 36, 'safety',
     CURRENT_TIMESTAMP),
    ('MANUAL_HANDLING', 'Manual handling', 36, 'safety',
     CURRENT_TIMESTAMP),
    ('HARNESS_INSPECTION', 'Harness inspection', 36, 'safety',
     CURRENT_TIMESTAMP);
CREATE INDEX idx_cert_requirements_type
    ON certification_requirements(certification_type_id);
CREATE INDEX idx_cert_requirements_kind
    ON certification_requirements(job_kind, role);
CREATE INDEX idx_crew_certs_member
    ON crew_certifications(member_id, certification_type_id);
CREATE INDEX idx_crew_certs_expiry ON crew_certifications(expires_on);
CREATE INDEX idx_training_member ON training_records(member_id, completed_on);
CREATE INDEX idx_training_expiry ON training_records(expires_on);
CREATE INDEX idx_permits_hire ON permits(hire_id, status);
CREATE INDEX idx_permits_site ON permits(site_id, status);
CREATE INDEX idx_permits_job ON permits(job_id, status);
CREATE INDEX idx_permits_expiry ON permits(status, expires_on);
CREATE INDEX idx_rams_hire ON risk_assessments(hire_id, status);
CREATE INDEX idx_rams_job ON risk_assessments(job_id, status);
CREATE INDEX idx_rams_site ON risk_assessments(site_id, status);
CREATE INDEX idx_rams_hazards ON risk_assessment_hazards(risk_assessment_id);
CREATE INDEX idx_incidents_occurred ON incidents(occurred_on, severity);
CREATE INDEX idx_incidents_status ON incidents(status, occurred_on);
CREATE INDEX idx_incidents_hire ON incidents(hire_id);
CREATE INDEX idx_incidents_job ON incidents(job_id);
CREATE INDEX idx_actions_incident ON corrective_actions(incident_id, status);
CREATE INDEX idx_actions_due ON corrective_actions(status, due_on);
"""
