"""Migration 17: insurance policies and claims.

A policy is cover bought for a period: kind, insurer, limit and
excess in integer cents, premium paid. A claim is money asked of
that policy, optionally tied to the incident, hire or job that
caused it. Settled money never exceeds the claim, and the excess
the yard bears is recorded separately from what the insurer pays,
so the claims ratio is arithmetic, not estimation.
"""

from __future__ import annotations

MIGRATION_17 = """
CREATE TABLE insurance_policies (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL
        CHECK (kind IN ('public_liability', 'employers_liability',
                        'plant', 'vehicle')),
    insurer TEXT NOT NULL,
    policy_number TEXT NOT NULL,
    cover_limit_cents INTEGER NOT NULL CHECK (cover_limit_cents > 0),
    excess_cents INTEGER NOT NULL DEFAULT 0 CHECK (excess_cents >= 0),
    premium_cents INTEGER NOT NULL DEFAULT 0 CHECK (premium_cents >= 0),
    valid_from TEXT NOT NULL,
    valid_to TEXT NOT NULL CHECK (valid_to >= valid_from),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'cancelled')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    cancelled_by TEXT,
    cancelled_at TEXT,
    cancel_reason TEXT,
    CHECK (excess_cents < cover_limit_cents),
    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
CREATE INDEX idx_policies_kind_valid
    ON insurance_policies(kind, status, valid_to);
CREATE TABLE insurance_claims (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    policy_id INTEGER NOT NULL REFERENCES insurance_policies(id),
    incident_id INTEGER REFERENCES incidents(id),
    hire_id INTEGER REFERENCES hires(id),
    job_id INTEGER REFERENCES jobs(id),
    occurred_on TEXT NOT NULL,
    notified_on TEXT NOT NULL CHECK (notified_on >= occurred_on),
    description TEXT NOT NULL,
    amount_claimed_cents INTEGER NOT NULL
        CHECK (amount_claimed_cents > 0),
    excess_applied_cents INTEGER NOT NULL DEFAULT 0
        CHECK (excess_applied_cents >= 0),
    amount_settled_cents INTEGER
        CHECK (amount_settled_cents IS NULL OR amount_settled_cents >= 0),
    status TEXT NOT NULL DEFAULT 'notified'
        CHECK (status IN ('notified', 'assessed', 'settled',
                          'rejected', 'closed')),
    assessed_by TEXT,
    assessed_at TEXT,
    settled_on TEXT CHECK (settled_on IS NULL OR settled_on >= notified_on),
    rejection_reason TEXT,
    closed_on TEXT CHECK (closed_on IS NULL OR closed_on >= notified_on),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (excess_applied_cents <= amount_claimed_cents),
    CHECK (amount_settled_cents IS NULL
           OR amount_settled_cents + excess_applied_cents
              <= amount_claimed_cents),
    CHECK (status != 'settled'
           OR (amount_settled_cents IS NOT NULL AND settled_on IS NOT NULL)),
    CHECK (status != 'rejected' OR rejection_reason IS NOT NULL),
    CHECK (status != 'closed' OR closed_on IS NOT NULL)
);
CREATE INDEX idx_claims_policy ON insurance_claims(policy_id, status);
CREATE INDEX idx_claims_incident ON insurance_claims(incident_id);
CREATE INDEX idx_claims_hire ON insurance_claims(hire_id);
"""
