"""Migration 61: competency requirements, assessments, draft sessions.

Certification requirements say which cards a role must hold.
Competency is the level below the card: a role may need a course
at awareness (1), practitioner (2) or advanced (3) level whether
or not a card exists. Requirements are configured data -- no
requirement rows means no gaps, exactly like certification
requirements -- and assessments are append-only evidence: the
latest live assessment is the member's held level, so a
reassessment can lower it and an expiry can lapse it. Nothing is
inferred from attendance; a booked or completed session is not
an assessment.

Sessions gain a ``draft`` status so a suggested cohort can be
planned (and booked) before its date is confirmed. Publishing
moves draft to scheduled; completion still requires scheduled,
so a draft can never write training records.
"""

from __future__ import annotations

from standfast.schema_rebuild import rebuild, table_definition, widen
from standfast.schema_v33 import MIGRATION_33

_TABLES = """
CREATE TABLE competency_requirements (
    id INTEGER PRIMARY KEY,
    role TEXT NOT NULL
        CHECK (role IN ('supervisor', 'advanced', 'scaffolder',
                        'labourer', 'driver')),
    course_id INTEGER NOT NULL REFERENCES training_courses(id),
    required_level INTEGER NOT NULL CHECK (required_level BETWEEN 1 AND 3),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (role, course_id)
);
CREATE TABLE competency_assessments (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    course_id INTEGER NOT NULL REFERENCES training_courses(id),
    level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 3),
    assessed_on TEXT NOT NULL,
    expires_on TEXT CHECK (expires_on IS NULL OR expires_on >= assessed_on),
    assessor TEXT NOT NULL,
    evidence TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_competency_member
    ON competency_assessments(member_id, course_id, assessed_on, id);
CREATE INDEX idx_competency_expiry
    ON competency_assessments(expires_on) WHERE expires_on IS NOT NULL;
"""

_SESSIONS = widen(
    table_definition(MIGRATION_33, "training_sessions"),
    "CHECK (status IN ('scheduled', 'completed', 'cancelled'))",
    "CHECK (status IN ('draft', 'scheduled', 'completed', 'cancelled'))",
)

MIGRATION_61 = _TABLES + rebuild(
    "training_sessions",
    _SESSIONS,
    "id, course_id, starts_on, start_time, end_time, location, trainer,"
    " capacity, status, cancel_reason, completed_by, completed_at, notes,"
    " created_by, created_at",
    "CREATE INDEX idx_training_sessions_date ON training_sessions(starts_on, status);",
    suffix="pre_v61",
)
