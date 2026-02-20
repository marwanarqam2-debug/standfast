"""Migration 63: portal access grants and access log.

Portal packs (migration 44) say what a customer receives; a grant
says which named contact at that customer may see which sections,
and between which dates. Expiry is derived from the window, never
stored as a status someone forgot to update; revocation is stored,
with a reason, because it is a decision. The access log is
record-only, like the packs themselves: it proves a check or a
generation happened under a grant, it sends nothing anywhere.
"""

MIGRATION_63 = """
CREATE TABLE portal_access_grants (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    contact_name TEXT NOT NULL,
    contact_email TEXT NOT NULL,
    sections TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'revoked')),
    valid_from TEXT NOT NULL,
    valid_to TEXT NOT NULL,
    notes TEXT,
    granted_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_by TEXT,
    revoked_on TEXT,
    revoke_reason TEXT,
    CHECK (valid_from <= valid_to),
    CHECK ((status = 'revoked') = (revoked_by IS NOT NULL)),
    CHECK ((status = 'revoked') = (revoke_reason IS NOT NULL))
);
CREATE INDEX idx_portal_grants_customer
    ON portal_access_grants(customer_id, status, valid_to);
CREATE TABLE portal_access_log (
    id INTEGER PRIMARY KEY,
    grant_id INTEGER NOT NULL REFERENCES portal_access_grants(id),
    pack_id INTEGER REFERENCES portal_packs(id),
    generation_id INTEGER REFERENCES portal_pack_generations(id),
    action TEXT NOT NULL
        CHECK (action IN ('check', 'generate')),
    outcome TEXT NOT NULL
        CHECK (outcome IN ('allowed', 'denied')),
    sections TEXT,
    detail TEXT,
    recorded_on TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    CHECK (action != 'generate' OR pack_id IS NOT NULL),
    CHECK (outcome != 'allowed' OR action != 'generate'
           OR generation_id IS NOT NULL)
);
CREATE INDEX idx_portal_access_log_grant
    ON portal_access_log(grant_id, recorded_on, id);
"""
