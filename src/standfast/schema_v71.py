"""Migration 71: handover certificates and supplier reviews.

A handover certificate is the signed record that an erected
scaffold changed hands: it snapshots the tag colour and the
inspection it rests on, names both signatories with their roles,
and expires with the inspection cycle instead of outliving it.
Revocation is recorded, never deleted, so a certificate that was
withdrawn still answers for itself.

A supplier review case snapshots the derived performance score at
opening; the decision -- preferred, approved, watch or suspend --
is segregated from whoever opened the case. Receipt lines gain a
rejected quantity so quality is measured from what the yard
actually turned away, not assumed.
"""

MIGRATION_71 = """
CREATE TABLE handover_certificates (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    tag_id INTEGER REFERENCES scaffold_tags(id),
    inspection_id INTEGER REFERENCES inspections(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'issued', 'revoked')),
    tag_kind TEXT CHECK (tag_kind IN ('green', 'amber')),
    inspection_result TEXT CHECK (inspection_result IN ('pass', 'advisory')),
    issued_on TEXT,
    issued_by TEXT,
    issuer_name TEXT,
    issuer_role TEXT CHECK (issuer_role IN
        ('scaffolder', 'supervisor', 'inspector', 'manager')),
    receiver_name TEXT,
    receiver_role TEXT CHECK (receiver_role IN
        ('client', 'principal_contractor', 'site_manager', 'tenant')),
    accepted_on TEXT,
    expires_on TEXT,
    revoked_on TEXT,
    revoked_by TEXT,
    revoke_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status != 'draft') = (issued_on IS NOT NULL)),
    CHECK ((status != 'draft') = (accepted_on IS NOT NULL)),
    CHECK (status = 'draft' OR tag_kind IS NOT NULL),
    CHECK (status = 'draft' OR expires_on IS NOT NULL),
    CHECK ((status = 'revoked') = (revoked_by IS NOT NULL)),
    CHECK (status != 'revoked' OR revoke_reason IS NOT NULL),
    CHECK (expires_on IS NULL OR issued_on IS NULL OR expires_on >= issued_on)
);
CREATE INDEX idx_handover_hire ON handover_certificates(hire_id, status, id);
CREATE INDEX idx_handover_expiry ON handover_certificates(status, expires_on, id);
CREATE TABLE supplier_review_cases (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'decided', 'cancelled')),
    opened_on TEXT NOT NULL,
    opened_by TEXT NOT NULL,
    score_bp INTEGER CHECK (score_bp BETWEEN 0 AND 10000),
    decision TEXT CHECK (decision IN
        ('preferred', 'approved', 'watch', 'suspend')),
    decided_on TEXT,
    decided_by TEXT,
    decision_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK ((status = 'decided') = (decision IS NOT NULL)),
    CHECK ((status = 'decided') = (decided_by IS NOT NULL)),
    CHECK (status != 'decided' OR decided_by != opened_by),
    CHECK (status != 'cancelled' OR decision_reason IS NOT NULL)
);
CREATE INDEX idx_supplier_review_supplier
    ON supplier_review_cases(supplier_id, status, id);
ALTER TABLE goods_receipt_lines
    ADD COLUMN rejected_quantity INTEGER NOT NULL DEFAULT 0
    CHECK (rejected_quantity >= 0 AND rejected_quantity <= quantity);
"""
