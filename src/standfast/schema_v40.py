"""Migration 40: customer service requests with SLA.

A request is what the customer asked for -- extend a hire, off-hire
it, inspect it, repair something, collect it -- recorded before
anyone acts, with an SLA due date frozen at creation from the
kind's target. Conversion turns a request into the real work: a
scheduled job, or a hire extension variation. The request keeps
the link to what it became, so ageing and SLA reports can show
both the ask and the outcome. Nothing converts twice.
"""

from __future__ import annotations

MIGRATION_40 = """
CREATE TABLE service_requests (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    hire_id INTEGER REFERENCES hires(id),
    site_id INTEGER REFERENCES sites(id),
    kind TEXT NOT NULL
        CHECK (kind IN ('extend', 'off_hire', 'inspection', 'repair',
                        'collection', 'other')),
    priority TEXT NOT NULL DEFAULT 'normal'
        CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'triaged', 'scheduled', 'completed',
                          'cancelled', 'rejected')),
    title TEXT NOT NULL,
    description TEXT,
    requested_on TEXT NOT NULL,
    requested_by TEXT,
    sla_due_on TEXT NOT NULL,
    sla_days INTEGER NOT NULL CHECK (sla_days BETWEEN 0 AND 365),
    extend_to_date TEXT,
    triaged_by TEXT,
    triaged_at TEXT,
    scheduled_job_id INTEGER REFERENCES jobs(id),
    converted_hire_id INTEGER REFERENCES hires(id),
    completed_on TEXT,
    completed_by TEXT,
    outcome_notes TEXT,
    cancelled_on TEXT,
    cancel_reason TEXT,
    rejected_on TEXT,
    reject_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'completed') = (completed_on IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancelled_on IS NOT NULL)),
    CHECK ((status = 'rejected') = (rejected_on IS NOT NULL)),
    CHECK (kind != 'extend' OR extend_to_date IS NOT NULL)
);
CREATE INDEX idx_service_requests_status
    ON service_requests(status, sla_due_on);
CREATE INDEX idx_service_requests_customer
    ON service_requests(customer_id, status);
CREATE INDEX idx_service_requests_hire ON service_requests(hire_id);
"""
