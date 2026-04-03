"""Migration 66: hire extension requests.

A customer asking to keep a scaffold longer used to be an
immediate variation: whoever took the call moved the expected
end date. An extension request separates asking from deciding --
the request snapshots the hire's current end, the weekly total at
the snapshotted line rates, the extra chargeable weeks and exact
extension charge, and what re-resolving today's price lists would
charge instead, so the approver sees both numbers. Approval is
segregated from whoever recorded the request, and applying an
approved request re-runs the stock and credit rechecks and moves
the end date exactly once; a hire whose end has moved since the
request is stale and refuses rather than extending from a date
nobody approved.
"""

MIGRATION_66 = """
CREATE TABLE hire_extension_requests (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    requested_by TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    requested_on TEXT NOT NULL,
    current_expected_end TEXT NOT NULL,
    requested_end TEXT NOT NULL,
    expires_on TEXT,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'withdrawn', 'applied')),
    extra_weeks INTEGER NOT NULL CHECK (extra_weeks >= 0),
    weekly_total_cents INTEGER NOT NULL CHECK (weekly_total_cents >= 0),
    extension_charge_cents INTEGER NOT NULL CHECK (extension_charge_cents >= 0),
    reresolved_weekly_total_cents INTEGER NOT NULL
        CHECK (reresolved_weekly_total_cents >= 0),
    rate_variance_bp INTEGER,
    credit_ok INTEGER CHECK (credit_ok IN (0, 1)),
    stock_ok INTEGER CHECK (stock_ok IN (0, 1)),
    decided_by TEXT,
    decided_on TEXT,
    decision_reason TEXT,
    applied_by TEXT,
    applied_on TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    CHECK (requested_end > current_expected_end),
    CHECK (expires_on IS NULL OR expires_on >= requested_on),
    CHECK ((status IN ('approved', 'rejected', 'withdrawn', 'applied'))
        = (decided_by IS NOT NULL)),
    CHECK ((status = 'applied') = (applied_by IS NOT NULL)),
    CHECK (status NOT IN ('approved', 'rejected', 'applied')
        OR decided_by != recorded_by)
);
CREATE UNIQUE INDEX idx_extension_one_pending
    ON hire_extension_requests(hire_id) WHERE status = 'pending';
CREATE INDEX idx_extension_status
    ON hire_extension_requests(status, requested_on, id);
CREATE INDEX idx_extension_hire
    ON hire_extension_requests(hire_id, id);
"""
