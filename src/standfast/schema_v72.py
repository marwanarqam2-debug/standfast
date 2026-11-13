"""Migration 72: crew welfare, design checks, yard slotting.

A welfare check snapshots one member's worked minutes over a stated
window -- total, overtime, rest days and the longest unbroken streak
-- and derives a fatigue band from configured thresholds, so the
band is arithmetic, not opinion. Actions arising from a check are
segregated: whoever raised an action cannot mark it done. Near
misses are logged with a reporter and reviewed by someone else.

A design check is the independent look at a saved design: the
checker is never the designer, findings carry severity, and sign-off
is refused while critical findings stand open. A slotting plan
records where fast-moving components should live, ranked by exact
pick frequency, and applies as draft transfers -- never as a silent
stock move.
"""

MIGRATION_72 = """
CREATE TABLE welfare_checks (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'completed', 'cancelled')),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL CHECK (period_end >= period_start),
    worked_minutes INTEGER NOT NULL CHECK (worked_minutes >= 0),
    overtime_minutes INTEGER NOT NULL CHECK (overtime_minutes >= 0),
    travel_minutes INTEGER NOT NULL DEFAULT 0 CHECK (travel_minutes >= 0),
    days_worked INTEGER NOT NULL CHECK (days_worked >= 0),
    rest_days INTEGER NOT NULL CHECK (rest_days >= 0),
    longest_streak_days INTEGER NOT NULL CHECK (longest_streak_days >= 0),
    fatigue_band TEXT NOT NULL
        CHECK (fatigue_band IN ('ok', 'watch', 'high')),
    findings TEXT,
    checked_by TEXT NOT NULL,
    checked_on TEXT NOT NULL,
    completed_by TEXT,
    completed_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (overtime_minutes <= worked_minutes),
    CHECK ((status = 'completed') = (completed_by IS NOT NULL)),
    CHECK (status != 'completed' OR completed_by != checked_by),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
CREATE INDEX idx_welfare_member ON welfare_checks(member_id, status, id);
CREATE INDEX idx_welfare_band ON welfare_checks(fatigue_band, status, id);
CREATE TABLE welfare_actions (
    id INTEGER PRIMARY KEY,
    welfare_check_id INTEGER NOT NULL REFERENCES welfare_checks(id),
    kind TEXT NOT NULL
        CHECK (kind IN ('rest_day', 'overtime_cap', 'training',
                        'medical_referral', 'supervision', 'other')),
    description TEXT NOT NULL,
    owner TEXT NOT NULL,
    due_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'done', 'cancelled')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_by TEXT,
    completed_on TEXT,
    evidence TEXT,
    cancel_reason TEXT,
    CHECK ((status = 'done') = (completed_by IS NOT NULL)),
    CHECK (status != 'done' OR completed_by != created_by),
    CHECK (status != 'done' OR evidence IS NOT NULL),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
CREATE INDEX idx_welfare_actions_check
    ON welfare_actions(welfare_check_id, status, id);
CREATE TABLE near_miss_log (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    occurred_on TEXT NOT NULL,
    site_id INTEGER REFERENCES sites(id),
    member_id INTEGER REFERENCES crew_members(id),
    welfare_check_id INTEGER REFERENCES welfare_checks(id),
    category TEXT NOT NULL
        CHECK (category IN ('falling_object', 'slip_trip', 'manual_handling',
                            'vehicle', 'electrical', 'structural',
                            'weather', 'other')),
    severity TEXT NOT NULL
        CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    description TEXT NOT NULL,
    immediate_action TEXT,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'reviewed', 'closed')),
    reported_by TEXT NOT NULL,
    reviewed_by TEXT,
    reviewed_on TEXT,
    review_notes TEXT,
    created_at TEXT NOT NULL,
    CHECK ((status != 'open') = (reviewed_by IS NOT NULL)),
    CHECK (status = 'open' OR reviewed_by != reported_by),
    CHECK (status != 'closed' OR review_notes IS NOT NULL)
);
CREATE INDEX idx_near_miss_status ON near_miss_log(status, severity, id);
CREATE TABLE design_checks (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    design_id INTEGER NOT NULL REFERENCES designs(id),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'signed_off', 'rejected', 'cancelled')),
    designer TEXT NOT NULL,
    checker TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    requested_on TEXT NOT NULL,
    verdict TEXT CHECK (verdict IN ('pass', 'pass_with_comments', 'fail')),
    summary TEXT,
    decided_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (checker != designer),
    CHECK ((status IN ('signed_off', 'rejected')) = (verdict IS NOT NULL)),
    CHECK (status != 'signed_off' OR verdict != 'fail'),
    CHECK (status != 'rejected' OR verdict = 'fail'),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
CREATE INDEX idx_design_checks_design ON design_checks(design_id, status, id);
CREATE TABLE design_check_findings (
    id INTEGER PRIMARY KEY,
    design_check_id INTEGER NOT NULL REFERENCES design_checks(id),
    severity TEXT NOT NULL
        CHECK (severity IN ('info', 'minor', 'major', 'critical')),
    category TEXT NOT NULL
        CHECK (category IN ('geometry', 'loads', 'ties', 'access',
                            'materials', 'documentation')),
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'resolved', 'accepted')),
    raised_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_by TEXT,
    resolved_on TEXT,
    resolution TEXT,
    CHECK ((status != 'open') = (resolved_by IS NOT NULL)),
    CHECK (status = 'open' OR resolution IS NOT NULL),
    CHECK (severity != 'critical' OR status != 'accepted')
);
CREATE INDEX idx_design_findings_check
    ON design_check_findings(design_check_id, status, severity, id);
CREATE TABLE slotting_plans (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    yard_id INTEGER NOT NULL REFERENCES yards(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'applied', 'archived')),
    window_days INTEGER NOT NULL CHECK (window_days > 0),
    as_of TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    applied_by TEXT,
    applied_on TEXT,
    notes TEXT,
    CHECK ((status = 'applied') = (applied_by IS NOT NULL)),
    CHECK (status != 'applied' OR applied_by != created_by)
);
CREATE INDEX idx_slotting_yard ON slotting_plans(yard_id, status, id);
CREATE TABLE slotting_plan_lines (
    id INTEGER PRIMARY KEY,
    slotting_plan_id INTEGER NOT NULL REFERENCES slotting_plans(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    from_location_id INTEGER NOT NULL REFERENCES yard_locations(id),
    to_location_id INTEGER NOT NULL REFERENCES yard_locations(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    pick_events INTEGER NOT NULL CHECK (pick_events >= 0),
    pick_quantity INTEGER NOT NULL CHECK (pick_quantity >= 0),
    velocity_bp INTEGER CHECK (velocity_bp BETWEEN 0 AND 10000),
    transfer_order_id INTEGER REFERENCES transfer_orders(id),
    CHECK (from_location_id != to_location_id),
    UNIQUE (slotting_plan_id, component_id, from_location_id)
);
CREATE INDEX idx_slotting_lines_plan
    ON slotting_plan_lines(slotting_plan_id, id);
"""
