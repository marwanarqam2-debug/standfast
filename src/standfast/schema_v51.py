"""Migration 51: internal quality audits.

An audit is scheduled against a yard, a site, a customer or a
named process, carried out by a named auditor, and closed by
someone else: the person who did the fieldwork cannot sign off
their own audit. Findings carry a severity and may link to the
incident or inspection defect that prompted them, so the audit
trail joins up instead of duplicating it. Corrective actions
hang off findings with an owner and a due date; completion and
verification are separate stated steps by different people, and
an audit cannot close while an action is still unverified.
"""

from __future__ import annotations

MIGRATION_51 = """
CREATE TABLE quality_audits (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    scope_kind TEXT NOT NULL
        CHECK (scope_kind IN ('yard', 'site', 'customer', 'process')),
    yard_id INTEGER REFERENCES yards(id),
    site_id INTEGER REFERENCES sites(id),
    customer_id INTEGER REFERENCES customers(id),
    process_name TEXT,
    auditor TEXT NOT NULL,
    scheduled_on TEXT NOT NULL,
    due_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled'
        CHECK (status IN ('scheduled', 'in_progress', 'completed',
                          'closed', 'cancelled')),
    started_on TEXT,
    started_by TEXT,
    completed_on TEXT,
    completed_by TEXT,
    closed_on TEXT,
    closed_by TEXT,
    closure_notes TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (due_on >= scheduled_on),
    CHECK ((scope_kind = 'yard') = (yard_id IS NOT NULL)),
    CHECK ((scope_kind = 'site') = (site_id IS NOT NULL)),
    CHECK ((scope_kind = 'customer') = (customer_id IS NOT NULL)),
    CHECK ((scope_kind = 'process') = (process_name IS NOT NULL)),
    CHECK (status NOT IN ('in_progress', 'completed', 'closed')
           OR (started_on IS NOT NULL AND started_by IS NOT NULL)),
    CHECK (status NOT IN ('completed', 'closed')
           OR (completed_on IS NOT NULL AND completed_by IS NOT NULL)),
    CHECK (status != 'closed'
           OR (closed_on IS NOT NULL AND closed_by IS NOT NULL
               AND closed_by != completed_by)),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL),
    CHECK (started_on IS NULL OR started_on >= scheduled_on),
    CHECK (completed_on IS NULL OR started_on IS NULL
           OR completed_on >= started_on),
    CHECK (closed_on IS NULL OR completed_on IS NULL
           OR closed_on >= completed_on)
);
CREATE INDEX idx_quality_audits_status
    ON quality_audits(status, due_on);
CREATE INDEX idx_quality_audits_auditor
    ON quality_audits(auditor, status);

CREATE TABLE quality_audit_findings (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    audit_id INTEGER NOT NULL REFERENCES quality_audits(id),
    category TEXT NOT NULL,
    severity TEXT NOT NULL
        CHECK (severity IN ('observation', 'minor', 'major', 'critical')),
    description TEXT NOT NULL,
    requirement_ref TEXT,
    incident_id INTEGER REFERENCES incidents(id),
    defect_id INTEGER REFERENCES inspection_defects(id),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'actioned', 'closed', 'accepted')),
    raised_by TEXT NOT NULL,
    raised_at TEXT NOT NULL,
    closed_by TEXT,
    closed_on TEXT,
    closure_evidence TEXT,
    CHECK (status NOT IN ('closed', 'accepted')
           OR (closed_by IS NOT NULL AND closed_on IS NOT NULL
               AND closure_evidence IS NOT NULL))
);
CREATE INDEX idx_audit_findings_audit
    ON quality_audit_findings(audit_id, status, severity);
CREATE INDEX idx_audit_findings_incident
    ON quality_audit_findings(incident_id);
CREATE INDEX idx_audit_findings_defect
    ON quality_audit_findings(defect_id);

CREATE TABLE quality_corrective_actions (
    id INTEGER PRIMARY KEY,
    finding_id INTEGER NOT NULL REFERENCES quality_audit_findings(id),
    description TEXT NOT NULL,
    owner TEXT NOT NULL,
    due_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'completed', 'verified', 'cancelled')),
    completed_by TEXT,
    completed_on TEXT,
    completion_note TEXT,
    verified_by TEXT,
    verified_on TEXT,
    verification_note TEXT,
    cancel_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status NOT IN ('completed', 'verified')
           OR (completed_by IS NOT NULL AND completed_on IS NOT NULL
               AND completion_note IS NOT NULL)),
    CHECK (status != 'verified'
           OR (verified_by IS NOT NULL AND verified_on IS NOT NULL
               AND verification_note IS NOT NULL
               AND verified_by != completed_by)),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL),
    CHECK (verified_on IS NULL OR completed_on IS NULL
           OR verified_on >= completed_on)
);
CREATE INDEX idx_corrective_actions_finding
    ON quality_corrective_actions(finding_id, status);
CREATE INDEX idx_corrective_actions_due
    ON quality_corrective_actions(status, due_on);
"""
