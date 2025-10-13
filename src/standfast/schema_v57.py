"""Migration 57: approval chains, steps and delegations.

A chain is a multi-step approval over one subject (a purchase
order, a proposed customer discount, a proposed credit limit).
Steps are decided in order; each step names either a required
role or a named approver, never both and never neither, so who
may decide is data rather than convention. The requester can
never decide a step on their own chain, and no actor may decide
two steps of one chain -- both rules live in the service, and
the requester rule is repeated in the schema where the columns
allow it. A delegation lets a named approver hand their
authority to someone else for a stated date window, optionally
for one subject kind only; it never widens beyond that window.
Chains expire: a pending chain past its expiry date can no
longer be decided and is swept to ``expired``.
"""

MIGRATION_57 = """
CREATE TABLE approval_chains (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    subject_kind TEXT NOT NULL
        CHECK (subject_kind IN ('purchase_order', 'price_discount',
                                'credit_limit')),
    subject_id INTEGER NOT NULL,
    subject_reference TEXT NOT NULL,
    title TEXT NOT NULL,
    amount_cents INTEGER CHECK (amount_cents IS NULL OR amount_cents >= 0),
    amount_bp INTEGER
        CHECK (amount_bp IS NULL OR amount_bp BETWEEN 0 AND 10000),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected',
                          'cancelled', 'expired')),
    requested_by TEXT NOT NULL,
    requested_on TEXT NOT NULL,
    expires_on TEXT NOT NULL CHECK (expires_on >= requested_on),
    decided_on TEXT,
    applied_by TEXT,
    applied_on TEXT,
    cancelled_by TEXT,
    cancelled_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (subject_kind != 'price_discount' OR amount_bp IS NOT NULL),
    CHECK (subject_kind = 'price_discount' OR amount_cents IS NOT NULL),
    CHECK (status NOT IN ('approved', 'rejected') OR decided_on IS NOT NULL),
    CHECK (status != 'cancelled' OR (
        cancel_reason IS NOT NULL AND cancelled_by IS NOT NULL
        AND cancelled_on IS NOT NULL)),
    CHECK (applied_on IS NULL OR status = 'approved')
);
CREATE UNIQUE INDEX idx_approval_chains_one_pending
    ON approval_chains(subject_kind, subject_id)
    WHERE status = 'pending';
CREATE INDEX idx_approval_chains_status
    ON approval_chains(status, expires_on);
CREATE INDEX idx_approval_chains_subject
    ON approval_chains(subject_kind, subject_id, id);

CREATE TABLE approval_steps (
    id INTEGER PRIMARY KEY,
    chain_id INTEGER NOT NULL REFERENCES approval_chains(id),
    step_number INTEGER NOT NULL CHECK (step_number >= 1),
    required_role TEXT
        CHECK (required_role IS NULL OR required_role IN
            ('supervisor', 'manager', 'director', 'finance')),
    named_approver TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_by TEXT,
    decided_on TEXT,
    decided_as_role TEXT,
    delegated_from TEXT,
    decision_notes TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (chain_id, step_number),
    CHECK ((required_role IS NULL) != (named_approver IS NULL)),
    CHECK (status = 'pending' OR (
        decided_by IS NOT NULL AND decided_on IS NOT NULL)),
    CHECK (status != 'pending' OR decided_by IS NULL)
);
CREATE INDEX idx_approval_steps_chain
    ON approval_steps(chain_id, step_number);

CREATE TABLE approval_delegations (
    id INTEGER PRIMARY KEY,
    delegator TEXT NOT NULL,
    delegate TEXT NOT NULL CHECK (delegate != delegator),
    subject_kind TEXT
        CHECK (subject_kind IS NULL OR subject_kind IN
            ('purchase_order', 'price_discount', 'credit_limit')),
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL CHECK (ends_on >= starts_on),
    reason TEXT NOT NULL,
    created_by TEXT NOT NULL,
    revoked_by TEXT,
    revoked_on TEXT,
    revoke_reason TEXT,
    created_at TEXT NOT NULL,
    CHECK (revoked_on IS NULL OR (
        revoked_by IS NOT NULL AND revoke_reason IS NOT NULL))
);
CREATE INDEX idx_approval_delegations_delegate
    ON approval_delegations(delegate, starts_on, ends_on);
"""
