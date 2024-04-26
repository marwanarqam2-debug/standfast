"""Migration 36: payroll pay runs and configured deductions.

A pay run gathers approved timesheets for a period into per-member
lines: gross is the timesheets' snapshotted cost, deductions come
from configured rules (basis points of gross and/or flat cents,
optionally capped) snapshotted onto each line, and net is exact
integer cents. Deductions are yard-configured data, labelled as
such everywhere -- Standfast holds no tax tables and makes no
claim that a configured rule matches any jurisdiction's law.

A timesheet belongs to at most one pay run (unique link); paying
the run marks its timesheets paid in the same transaction, so the
labour reports and payroll can never disagree about what was paid.
Cancelling an unpaid run deletes the links, freeing the sheets.
"""

from __future__ import annotations

MIGRATION_36 = """
CREATE TABLE deduction_rules (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('bp', 'flat')),
    rate_bp INTEGER CHECK (rate_bp IS NULL OR rate_bp BETWEEN 0 AND 10000),
    flat_cents INTEGER CHECK (flat_cents IS NULL OR flat_cents >= 0),
    cap_cents INTEGER CHECK (cap_cents IS NULL OR cap_cents >= 0),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'archived')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    archived_by TEXT,
    archived_at TEXT,
    CHECK ((kind = 'bp') = (rate_bp IS NOT NULL)),
    CHECK ((kind = 'flat') = (flat_cents IS NOT NULL)),
    CHECK ((status = 'archived') = (archived_at IS NOT NULL))
);
CREATE TABLE pay_runs (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL CHECK (period_end >= period_start),
    pay_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'approved', 'paid', 'cancelled')),
    gross_cents INTEGER NOT NULL DEFAULT 0 CHECK (gross_cents >= 0),
    deductions_cents INTEGER NOT NULL DEFAULT 0 CHECK (deductions_cents >= 0),
    net_cents INTEGER NOT NULL DEFAULT 0 CHECK (net_cents >= 0),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    approved_by TEXT,
    approved_at TEXT,
    paid_by TEXT,
    paid_at TEXT,
    payment_method TEXT
        CHECK (payment_method IS NULL OR payment_method IN
            ('bank_transfer', 'cash', 'cheque', 'other')),
    payment_reference TEXT,
    cancelled_by TEXT,
    cancelled_at TEXT,
    cancel_reason TEXT,
    CHECK (net_cents = gross_cents - deductions_cents),
    CHECK (status NOT IN ('approved', 'paid')
        OR (approved_by IS NOT NULL AND approved_by != created_by)),
    CHECK ((status = 'paid') = (paid_at IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL))
);
CREATE INDEX idx_pay_runs_status ON pay_runs(status, pay_date);
CREATE TABLE pay_run_lines (
    id INTEGER PRIMARY KEY,
    pay_run_id INTEGER NOT NULL REFERENCES pay_runs(id),
    member_id INTEGER NOT NULL REFERENCES crew_members(id),
    minutes INTEGER NOT NULL DEFAULT 0 CHECK (minutes >= 0),
    gross_cents INTEGER NOT NULL CHECK (gross_cents >= 0),
    deductions_cents INTEGER NOT NULL DEFAULT 0 CHECK (deductions_cents >= 0),
    net_cents INTEGER NOT NULL CHECK (net_cents >= 0),
    UNIQUE (pay_run_id, member_id),
    CHECK (net_cents = gross_cents - deductions_cents)
);
CREATE INDEX idx_pay_run_lines_member ON pay_run_lines(member_id, pay_run_id);
CREATE TABLE pay_run_line_deductions (
    id INTEGER PRIMARY KEY,
    pay_run_line_id INTEGER NOT NULL REFERENCES pay_run_lines(id),
    deduction_rule_id INTEGER REFERENCES deduction_rules(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('bp', 'flat')),
    rate_bp INTEGER,
    flat_cents INTEGER,
    cap_cents INTEGER,
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0)
);
CREATE INDEX idx_pay_deductions_line ON pay_run_line_deductions(pay_run_line_id);
CREATE TABLE pay_run_timesheets (
    id INTEGER PRIMARY KEY,
    pay_run_id INTEGER NOT NULL REFERENCES pay_runs(id),
    timesheet_id INTEGER NOT NULL UNIQUE REFERENCES timesheets(id)
);
CREATE INDEX idx_pay_run_timesheets_run ON pay_run_timesheets(pay_run_id);
"""
