"""Migration 56: incident investigations.

An investigation is the formal follow-up to an incident: evidence
is logged append-only while it is open, it concludes with a root
cause in a closed category list, recommendations become corrective
actions on the incident (or are rejected with a reason), and
sign-off is segregated from both the lead investigator and whoever
concluded it -- in the schema as well as the service, so the rule
cannot be bypassed by writing rows directly. Only one live
(open or concluded) investigation per incident at a time.
"""

MIGRATION_56 = """
CREATE TABLE incident_investigations (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'concluded', 'signed_off', 'cancelled')),
    lead_investigator TEXT NOT NULL,
    opened_by TEXT NOT NULL,
    opened_on TEXT NOT NULL,
    due_on TEXT NOT NULL CHECK (due_on >= opened_on),
    root_cause_category TEXT
        CHECK (root_cause_category IS NULL OR root_cause_category IN
            ('equipment', 'procedure', 'training', 'supervision',
             'environment', 'human_factors', 'design', 'maintenance',
             'other')),
    root_cause_detail TEXT,
    findings_summary TEXT,
    concluded_by TEXT,
    concluded_on TEXT,
    signed_off_by TEXT,
    signed_off_on TEXT,
    signoff_notes TEXT,
    cancelled_by TEXT,
    cancelled_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (status NOT IN ('concluded', 'signed_off') OR (
        root_cause_category IS NOT NULL AND root_cause_detail IS NOT NULL
        AND findings_summary IS NOT NULL AND concluded_by IS NOT NULL
        AND concluded_on IS NOT NULL AND concluded_on >= opened_on)),
    CHECK (status != 'signed_off' OR (
        signed_off_by IS NOT NULL AND signed_off_on IS NOT NULL
        AND signed_off_on >= concluded_on
        AND signed_off_by != lead_investigator
        AND signed_off_by != concluded_by)),
    CHECK (status != 'cancelled' OR (
        cancel_reason IS NOT NULL AND cancelled_by IS NOT NULL
        AND cancelled_on IS NOT NULL))
);
CREATE UNIQUE INDEX idx_investigations_one_live
    ON incident_investigations(incident_id)
    WHERE status IN ('open', 'concluded');
CREATE INDEX idx_investigations_status
    ON incident_investigations(status, due_on);

CREATE TABLE investigation_evidence (
    id INTEGER PRIMARY KEY,
    investigation_id INTEGER NOT NULL
        REFERENCES incident_investigations(id),
    kind TEXT NOT NULL
        CHECK (kind IN ('photo', 'document', 'statement',
                        'measurement', 'record', 'other')),
    description TEXT NOT NULL,
    reference_path TEXT,
    collected_by TEXT NOT NULL,
    collected_on TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_evidence_investigation
    ON investigation_evidence(investigation_id, collected_on, id);

CREATE TABLE investigation_recommendations (
    id INTEGER PRIMARY KEY,
    investigation_id INTEGER NOT NULL
        REFERENCES incident_investigations(id),
    description TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    owner TEXT NOT NULL,
    due_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'actioned', 'rejected')),
    corrective_action_id INTEGER REFERENCES corrective_actions(id),
    actioned_by TEXT,
    actioned_on TEXT,
    rejected_by TEXT,
    rejected_on TEXT,
    reject_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status != 'actioned' OR (
        corrective_action_id IS NOT NULL AND actioned_by IS NOT NULL
        AND actioned_on IS NOT NULL)),
    CHECK (status != 'rejected' OR (
        reject_reason IS NOT NULL AND rejected_by IS NOT NULL
        AND rejected_on IS NOT NULL)),
    CHECK (status != 'open' OR corrective_action_id IS NULL)
);
CREATE INDEX idx_recommendations_investigation
    ON investigation_recommendations(investigation_id, status, due_on);
"""
