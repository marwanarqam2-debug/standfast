"""Migration 13: labour, leave, availability and yard transfers.

Crew members gain an hourly rate (integer cents, 0 = not recorded) and
an overtime multiplier in basis points (15000 = time-and-a-half).
Timesheets are one member's week starting Monday; entries snapshot the
rate and multiplier they were costed at, so a later pay rise never
reprices history. Approval segregation (approver is not the submitter)
is enforced in the schema as well as the service.

Leave records and partial-day availability exceptions are what the
diary checks before promising a crew. Transfer orders move located
stock between yards through an explicit in-transit pool: dispatched
units sit at neither yard until received (or declared short), and the
reconciliation rule subtracts them from what yards are expected to
hold.
"""

from __future__ import annotations

MIGRATION_13 = """
ALTER TABLE crew_members ADD COLUMN hourly_rate_cents INTEGER NOT NULL DEFAULT 0
    CHECK (hourly_rate_cents >= 0);
ALTER TABLE crew_members ADD COLUMN overtime_multiplier_bp INTEGER NOT NULL DEFAULT 15000
    CHECK (overtime_multiplier_bp BETWEEN 10000 AND 40000);
CREATE TABLE timesheets (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    week_start TEXT NOT NULL CHECK (strftime('%w', week_start) = '1'),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'submitted', 'approved', 'rejected', 'paid')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    submitted_by TEXT,
    submitted_at TEXT,
    approved_by TEXT,
    approved_at TEXT,
    rejected_by TEXT,
    rejected_at TEXT,
    rejection_reason TEXT,
    paid_by TEXT,
    paid_at TEXT,
    UNIQUE (member_id, week_start),
    CHECK (status != 'submitted' OR submitted_by IS NOT NULL),
    CHECK (status NOT IN ('approved', 'paid')
        OR (submitted_by IS NOT NULL AND approved_by IS NOT NULL
            AND approved_by != submitted_by)),
    CHECK (status != 'rejected'
        OR (rejected_by IS NOT NULL AND rejection_reason IS NOT NULL)),
    CHECK (status != 'paid' OR (paid_by IS NOT NULL AND paid_at IS NOT NULL))
);
CREATE TABLE timesheet_entries (
    id INTEGER PRIMARY KEY,
    timesheet_id INTEGER NOT NULL REFERENCES timesheets(id),
    entry_date TEXT NOT NULL,
    job_id INTEGER REFERENCES jobs(id),
    minutes INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 1440),
    kind TEXT NOT NULL DEFAULT 'standard'
        CHECK (kind IN ('standard', 'overtime', 'travel', 'training',
                        'sick', 'holiday')),
    rate_cents_snapshot INTEGER NOT NULL CHECK (rate_cents_snapshot >= 0),
    overtime_multiplier_bp_snapshot INTEGER NOT NULL
        CHECK (overtime_multiplier_bp_snapshot BETWEEN 10000 AND 40000),
    cost_cents INTEGER NOT NULL CHECK (cost_cents >= 0),
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE leave_records (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    kind TEXT NOT NULL
        CHECK (kind IN ('holiday', 'sick', 'training', 'unpaid', 'other')),
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL CHECK (ends_on >= starts_on),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled')),
    reason TEXT,
    requested_by TEXT NOT NULL,
    decided_by TEXT,
    decided_at TEXT,
    decision_reason TEXT,
    created_at TEXT NOT NULL,
    CHECK (status NOT IN ('approved', 'rejected') OR decided_by IS NOT NULL),
    CHECK (status != 'rejected' OR decision_reason IS NOT NULL)
);
CREATE TABLE availability_exceptions (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    exception_date TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    reason TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((start_time IS NULL AND end_time IS NULL)
        OR (start_time IS NOT NULL AND end_time IS NOT NULL
            AND end_time > start_time)),
    UNIQUE (member_id, exception_date, start_time, end_time)
);
CREATE TABLE transfer_orders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    from_yard_id INTEGER NOT NULL REFERENCES yards(id),
    to_yard_id INTEGER NOT NULL REFERENCES yards(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'dispatched', 'part_received',
                          'received', 'cancelled')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    dispatched_by TEXT,
    dispatched_at TEXT,
    received_by TEXT,
    received_at TEXT,
    cancel_reason TEXT,
    CHECK (from_yard_id != to_yard_id),
    CHECK (status NOT IN ('dispatched', 'part_received', 'received')
        OR dispatched_at IS NOT NULL),
    CHECK (status != 'received' OR received_at IS NOT NULL),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
CREATE TABLE transfer_order_lines (
    id INTEGER PRIMARY KEY,
    transfer_order_id INTEGER NOT NULL REFERENCES transfer_orders(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    source_location_id INTEGER NOT NULL REFERENCES yard_locations(id),
    condition_pool TEXT NOT NULL DEFAULT 'serviceable'
        CHECK (condition_pool IN ('serviceable', 'damaged')),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    received_quantity INTEGER NOT NULL DEFAULT 0
        CHECK (received_quantity >= 0),
    variance_quantity INTEGER NOT NULL DEFAULT 0
        CHECK (variance_quantity >= 0),
    variance_reason TEXT,
    CHECK (received_quantity + variance_quantity <= quantity),
    CHECK (variance_quantity = 0 OR variance_reason IS NOT NULL)
);
CREATE INDEX idx_timesheets_member_week ON timesheets(member_id, week_start);
CREATE INDEX idx_timesheets_status ON timesheets(status, week_start);
CREATE INDEX idx_timesheet_entries_sheet ON timesheet_entries(timesheet_id, entry_date);
CREATE INDEX idx_timesheet_entries_job ON timesheet_entries(job_id);
CREATE INDEX idx_leave_member_dates ON leave_records(member_id, starts_on, ends_on);
CREATE INDEX idx_leave_status ON leave_records(status, starts_on);
CREATE INDEX idx_availability_member_date
    ON availability_exceptions(member_id, exception_date);
CREATE INDEX idx_transfer_orders_status ON transfer_orders(status, created_at);
CREATE INDEX idx_transfer_lines_order ON transfer_order_lines(transfer_order_id);
CREATE INDEX idx_transfer_lines_component ON transfer_order_lines(component_id);
"""
