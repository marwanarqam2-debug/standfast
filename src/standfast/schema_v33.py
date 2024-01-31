"""Migration 33: training courses, sessions and bookings.

Round 7 recorded training after the fact. This adds the planning
side: a course catalogue (optionally supporting a certification
type), scheduled sessions with a capacity, and bookings with a
waitlist. Completing a session writes the training records -- and,
for a pass on a course that supports a certification type when the
operator asks, grants the card -- so the plan and the evidence
stay one story. Attendance still never grants a card by itself:
the grant is an explicit completion option, audited as such.
"""

from __future__ import annotations

MIGRATION_33 = """
CREATE TABLE training_courses (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    provider TEXT,
    certification_type_id INTEGER REFERENCES certification_types(id),
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
    validity_months INTEGER CHECK (validity_months IS NULL OR validity_months > 0),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE training_sessions (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES training_courses(id),
    starts_on TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL CHECK (end_time > start_time),
    location TEXT,
    trainer TEXT,
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    status TEXT NOT NULL DEFAULT 'scheduled'
        CHECK (status IN ('scheduled', 'completed', 'cancelled')),
    cancel_reason TEXT,
    completed_by TEXT,
    completed_at TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL)),
    CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);
CREATE INDEX idx_training_sessions_date ON training_sessions(starts_on, status);
CREATE TABLE training_bookings (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES training_sessions(id),
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    status TEXT NOT NULL DEFAULT 'booked'
        CHECK (status IN ('booked', 'waitlisted', 'cancelled', 'attended', 'no_show')),
    result TEXT CHECK (result IS NULL OR result IN ('pass', 'fail', 'attended')),
    training_record_id INTEGER REFERENCES training_records(id),
    certification_id INTEGER REFERENCES crew_certifications(id),
    booked_by TEXT NOT NULL,
    booked_at TEXT NOT NULL,
    decided_by TEXT,
    decided_at TEXT,
    cancel_reason TEXT,
    CHECK ((status = 'attended') = (result IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL))
);
CREATE UNIQUE INDEX idx_training_booking_live
    ON training_bookings(session_id, member_id) WHERE status != 'cancelled';
CREATE INDEX idx_training_bookings_member ON training_bookings(member_id, status);
CREATE INDEX idx_training_bookings_session ON training_bookings(session_id, status, id);
"""
