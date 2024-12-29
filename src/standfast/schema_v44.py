"""Migration 44: customer portal packs.

A pack definition says which sections a customer receives and how
often. Generating a pack builds the document, stores its manifest
hash and a generation log row, and advances the due date.
Generation is record-only: nothing is sent anywhere, exactly like
the notification outbox -- a person decides what leaves the yard.
"""

from __future__ import annotations

MIGRATION_44 = """
CREATE TABLE portal_packs (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    name TEXT NOT NULL,
    sections TEXT NOT NULL,
    cadence TEXT NOT NULL
        CHECK (cadence IN ('weekly', 'monthly', 'quarterly')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'archived')),
    next_due_on TEXT NOT NULL,
    last_generated_on TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (customer_id, name)
);
CREATE TABLE portal_pack_generations (
    id INTEGER PRIMARY KEY,
    pack_id INTEGER NOT NULL REFERENCES portal_packs(id),
    generated_on TEXT NOT NULL,
    period_from TEXT NOT NULL,
    period_to TEXT NOT NULL,
    document_reference TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    section_counts TEXT NOT NULL,
    generated_by TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    CHECK (period_from <= period_to)
);
CREATE INDEX idx_portal_packs_due
    ON portal_packs(status, next_due_on);
CREATE INDEX idx_portal_generations_pack
    ON portal_pack_generations(pack_id, generated_on);
"""
