"""Migration 59: crew rostering.

A roster period is a dated plan (a week, a fortnight) built in
draft, then published by someone other than its creator.
Assignments are one row per member per day -- work with a shift
pattern, or an explicit rest day -- so rest rules are checked
over stated data rather than inferred from gaps. Shift patterns
are same-day (end after start) with unpaid break minutes;
working minutes are derived, never stored, so a pattern edit
cannot disagree with its own arithmetic. Published periods are
immutable through the service; corrections mean a new period.
"""

MIGRATION_59 = """
CREATE TABLE roster_periods (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL CHECK (ends_on >= starts_on),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'archived')),
    created_by TEXT NOT NULL,
    published_by TEXT,
    published_on TEXT,
    archived_by TEXT,
    archived_on TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (status != 'published' OR (
        published_by IS NOT NULL AND published_on IS NOT NULL
        AND published_by != created_by)),
    CHECK (status != 'archived' OR (
        archived_by IS NOT NULL AND archived_on IS NOT NULL))
);
CREATE INDEX idx_roster_periods_status
    ON roster_periods(status, starts_on, ends_on);

CREATE TABLE shift_patterns (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL CHECK (end_time > start_time),
    break_minutes INTEGER NOT NULL DEFAULT 0 CHECK (break_minutes >= 0),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'retired')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE roster_assignments (
    id INTEGER PRIMARY KEY,
    period_id INTEGER NOT NULL REFERENCES roster_periods(id),
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    pattern_id INTEGER REFERENCES shift_patterns(id),
    work_date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('work', 'rest')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (period_id, member_id, work_date),
    CHECK ((kind = 'work') = (pattern_id IS NOT NULL))
);
CREATE INDEX idx_roster_assignments_member
    ON roster_assignments(member_id, work_date);
CREATE INDEX idx_roster_assignments_period
    ON roster_assignments(period_id, work_date);
"""
