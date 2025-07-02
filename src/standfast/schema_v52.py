"""Migration 52: customer onboarding cases.

Onboarding is the gate before a customer exists: a case gathers
the prospective customer's details, then three stated checks --
credit check, insurance certificate, site survey -- each
recorded with who did it and what they found. Approval is
segregated from whoever opened the case, and activation is the
only step that creates the customer (and first site), in one
transaction with the case update, so a half-created account
cannot exist. A rejected case creates nothing and says why.
"""

from __future__ import annotations

MIGRATION_52 = """
CREATE TABLE onboarding_cases (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    company_name TEXT NOT NULL,
    contact_name TEXT,
    email TEXT,
    phone TEXT,
    address TEXT,
    requested_credit_limit_cents INTEGER NOT NULL DEFAULT 0
        CHECK (requested_credit_limit_cents >= 0),
    payment_terms_days INTEGER NOT NULL DEFAULT 30
        CHECK (payment_terms_days > 0),
    site_name TEXT,
    site_address TEXT,
    site_access_notes TEXT,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'in_checks', 'approved', 'rejected',
                          'activated', 'withdrawn')),
    opened_by TEXT NOT NULL,
    opened_on TEXT NOT NULL,
    approved_by TEXT,
    approved_on TEXT,
    approval_notes TEXT,
    rejected_by TEXT,
    rejected_on TEXT,
    rejection_reason TEXT,
    withdrawn_reason TEXT,
    customer_id INTEGER REFERENCES customers(id),
    site_id INTEGER REFERENCES sites(id),
    activated_by TEXT,
    activated_on TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (status NOT IN ('approved', 'activated')
           OR (approved_by IS NOT NULL AND approved_on IS NOT NULL
               AND approved_by != opened_by)),
    CHECK (status != 'rejected'
           OR (rejected_by IS NOT NULL AND rejected_on IS NOT NULL
               AND rejection_reason IS NOT NULL
               AND rejected_by != opened_by)),
    CHECK (status != 'activated'
           OR (customer_id IS NOT NULL AND activated_by IS NOT NULL
               AND activated_on IS NOT NULL)),
    CHECK (status != 'withdrawn' OR withdrawn_reason IS NOT NULL),
    CHECK (site_id IS NULL OR customer_id IS NOT NULL),
    CHECK (approved_on IS NULL OR approved_on >= opened_on),
    CHECK (activated_on IS NULL OR approved_on IS NULL
           OR activated_on >= approved_on)
);
CREATE INDEX idx_onboarding_status ON onboarding_cases(status, opened_on);
CREATE UNIQUE INDEX idx_onboarding_customer
    ON onboarding_cases(customer_id) WHERE customer_id IS NOT NULL;

CREATE TABLE onboarding_checks (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES onboarding_cases(id),
    check_kind TEXT NOT NULL
        CHECK (check_kind IN ('credit_check', 'insurance_certificate',
                              'site_survey')),
    outcome TEXT NOT NULL
        CHECK (outcome IN ('pass', 'fail', 'waived')),
    detail TEXT NOT NULL,
    evidence_ref TEXT,
    checked_by TEXT NOT NULL,
    checked_on TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (outcome != 'waived' OR evidence_ref IS NOT NULL)
);
CREATE INDEX idx_onboarding_checks_case
    ON onboarding_checks(case_id, check_kind, id);
"""
