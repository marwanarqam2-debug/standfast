"""Migration 62: yard safety audits.

Quality audits (migration 51) assure processes; a yard safety
audit walks one yard with a checklist. Each item is an area and a
check, answered pass, fail or not-applicable, with a severity.
A fail names the hazard and carries one corrective action with
an owner and due date; the owner completes it and someone else
verifies -- segregated in the service and, for the verifier
versus completer pair, in the schema too.

The score is pass over pass-plus-fail in basis points, stored at
completion so trend history does not move when items are later
verified; not-applicable items are excluded from both sides, and
an audit with no pass/fail items scores NULL, never a fabricated
100%.
"""

MIGRATION_62 = """
CREATE TABLE yard_audits (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    yard_id INTEGER NOT NULL REFERENCES yards(id),
    auditor TEXT NOT NULL,
    scheduled_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled'
        CHECK (status IN ('scheduled', 'in_progress', 'completed', 'cancelled')),
    started_on TEXT,
    started_by TEXT,
    completed_on TEXT,
    completed_by TEXT,
    score_bp INTEGER CHECK (score_bp IS NULL OR score_bp BETWEEN 0 AND 10000),
    cancel_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL)),
    CHECK ((status = 'completed') = (completed_on IS NOT NULL)),
    CHECK (status NOT IN ('in_progress', 'completed') OR started_on IS NOT NULL)
);
CREATE INDEX idx_yard_audits_yard ON yard_audits(yard_id, scheduled_on, id);
CREATE TABLE yard_audit_items (
    id INTEGER PRIMARY KEY,
    audit_id INTEGER NOT NULL REFERENCES yard_audits(id),
    area TEXT NOT NULL,
    check_text TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'minor'
        CHECK (severity IN ('observation', 'minor', 'major', 'critical')),
    outcome TEXT NOT NULL DEFAULT 'pending'
        CHECK (outcome IN ('pending', 'pass', 'fail', 'na')),
    hazard TEXT,
    action_owner TEXT,
    action_due_on TEXT,
    action_status TEXT NOT NULL DEFAULT 'none'
        CHECK (action_status IN ('none', 'open', 'completed', 'verified')),
    action_completed_by TEXT,
    action_completed_on TEXT,
    action_verified_by TEXT,
    action_verified_on TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (outcome != 'fail' OR hazard IS NOT NULL),
    CHECK ((action_status = 'none') = (action_owner IS NULL)),
    CHECK ((action_status IN ('completed', 'verified'))
           = (action_completed_by IS NOT NULL)),
    CHECK ((action_status = 'verified') = (action_verified_by IS NOT NULL)),
    CHECK (action_verified_by IS NULL
           OR action_verified_by != action_completed_by)
);
CREATE INDEX idx_yard_audit_items_audit
    ON yard_audit_items(audit_id, outcome, id);
CREATE INDEX idx_yard_audit_items_action
    ON yard_audit_items(action_status, action_due_on);
"""
