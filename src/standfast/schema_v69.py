"""Migration 69: insurance renewal cases and recorded quotes.

A policy expiring is a decision, not a date someone notices late.
A renewal case opens against the expiring policy, quotes are
recorded against it exactly as offered, and accepting one --
segregated from whoever opened the case -- creates the successor
policy in the same transaction. The case, its quotes and the
successor stay linked, so next year's renewal starts from what
was actually offered and chosen, not from memory.
"""

MIGRATION_69 = """
CREATE TABLE insurance_renewal_cases (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    policy_id INTEGER NOT NULL REFERENCES insurance_policies(id),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'accepted', 'declined', 'lapsed', 'cancelled')),
    opened_on TEXT NOT NULL,
    opened_by TEXT NOT NULL,
    due_on TEXT NOT NULL,
    accepted_quote_id INTEGER REFERENCES insurance_renewal_quotes(id),
    successor_policy_id INTEGER REFERENCES insurance_policies(id),
    decided_on TEXT,
    decided_by TEXT,
    decision_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK ((status = 'accepted') = (accepted_quote_id IS NOT NULL)),
    CHECK ((status = 'accepted') = (successor_policy_id IS NOT NULL)),
    CHECK ((status IN ('accepted', 'declined', 'lapsed', 'cancelled'))
        = (decided_by IS NOT NULL))
);
CREATE TABLE insurance_renewal_quotes (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES insurance_renewal_cases(id),
    insurer TEXT NOT NULL,
    policy_number TEXT NOT NULL,
    cover_limit_cents INTEGER NOT NULL CHECK (cover_limit_cents > 0),
    excess_cents INTEGER NOT NULL DEFAULT 0
        CHECK (excess_cents >= 0 AND excess_cents < cover_limit_cents),
    premium_cents INTEGER NOT NULL DEFAULT 0 CHECK (premium_cents >= 0),
    valid_from TEXT NOT NULL,
    valid_to TEXT NOT NULL,
    received_on TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (valid_to >= valid_from)
);
CREATE INDEX idx_renewal_cases_status ON insurance_renewal_cases(status, due_on, id);
CREATE INDEX idx_renewal_cases_policy ON insurance_renewal_cases(policy_id, id);
CREATE INDEX idx_renewal_quotes_case ON insurance_renewal_quotes(case_id, id);
"""
