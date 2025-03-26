"""Migration 47: customer disputes.

A dispute pins an exact amount of an invoice (or a hire) as
contested. While it is open, dunning for that invoice pauses --
chasing a customer for money they are formally disputing is how
accounts are lost. Resolution is segregated: whoever opened the
dispute cannot resolve it. Credit and write-off resolutions
issue a credit note for the disputed amount so the balance
moves exactly once; rejection and withdrawal move nothing.
"""

from __future__ import annotations

MIGRATION_47 = """
CREATE TABLE disputes (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    invoice_id INTEGER REFERENCES invoices(id),
    hire_id INTEGER REFERENCES hires(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'under_review', 'resolved_credit',
                          'resolved_writeoff', 'rejected', 'withdrawn')),
    opened_on TEXT NOT NULL,
    opened_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_on TEXT,
    resolved_by TEXT,
    resolution_notes TEXT,
    credit_note_id INTEGER REFERENCES credit_notes(id),
    CHECK (invoice_id IS NOT NULL OR hire_id IS NOT NULL),
    CHECK ((status IN ('resolved_credit', 'resolved_writeoff',
                        'rejected', 'withdrawn')) = (resolved_on IS NOT NULL)),
    CHECK ((status IN ('resolved_credit', 'resolved_writeoff',
                        'rejected', 'withdrawn')) = (resolved_by IS NOT NULL)),
    CHECK (status NOT IN ('resolved_credit', 'resolved_writeoff')
           OR credit_note_id IS NOT NULL OR invoice_id IS NULL)
);
CREATE TABLE dispute_evidence (
    id INTEGER PRIMARY KEY,
    dispute_id INTEGER NOT NULL REFERENCES disputes(id),
    kind TEXT NOT NULL
        CHECK (kind IN ('note', 'document_path', 'customer_message', 'internal')),
    body TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX idx_disputes_invoice_status
    ON disputes(invoice_id, status);
CREATE INDEX idx_disputes_customer_status
    ON disputes(customer_id, status, opened_on);
CREATE INDEX idx_dispute_evidence_dispute
    ON dispute_evidence(dispute_id, id);
"""
