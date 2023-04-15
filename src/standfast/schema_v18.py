"""Migration 18: subcontractors, work orders, their invoices.

A subcontractor is a firm the yard buys labour from: trade, day
rate, and the insurance/certification expiry dates that gate new
work. A work order agrees a price for a job or hire; completion is
signed off by someone other than who raised it. Their invoice is
matched three ways -- agreed price, signed completion, invoiced
amount -- before anyone approves payment.
"""

from __future__ import annotations

MIGRATION_18 = """
CREATE TABLE subcontractors (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    trade TEXT NOT NULL,
    contact_name TEXT,
    email TEXT,
    phone TEXT,
    day_rate_cents INTEGER NOT NULL DEFAULT 0 CHECK (day_rate_cents >= 0),
    insurance_expires_on TEXT,
    certification TEXT,
    certification_expires_on TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'suspended')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_subcontractors_status ON subcontractors(status, trade);
CREATE TABLE subcontractor_work_orders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    subcontractor_id INTEGER NOT NULL REFERENCES subcontractors(id),
    job_id INTEGER REFERENCES jobs(id),
    hire_id INTEGER REFERENCES hires(id),
    description TEXT NOT NULL,
    agreed_price_cents INTEGER NOT NULL CHECK (agreed_price_cents > 0),
    scheduled_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'issued'
        CHECK (status IN ('issued', 'in_progress', 'completed',
                          'cancelled')),
    issued_by TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    started_on TEXT,
    completed_on TEXT CHECK (completed_on IS NULL OR completed_on >= scheduled_date),
    signed_off_by TEXT,
    signed_off_at TEXT,
    cancel_reason TEXT,
    CHECK (job_id IS NOT NULL OR hire_id IS NOT NULL),
    CHECK (status != 'completed'
           OR (completed_on IS NOT NULL AND signed_off_by IS NOT NULL)),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL),
    CHECK (signed_off_by IS NULL OR signed_off_by != issued_by)
);
CREATE INDEX idx_sub_work_orders_sub
    ON subcontractor_work_orders(subcontractor_id, status);
CREATE INDEX idx_sub_work_orders_job ON subcontractor_work_orders(job_id);
CREATE TABLE subcontractor_invoices (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    work_order_id INTEGER NOT NULL UNIQUE
        REFERENCES subcontractor_work_orders(id),
    subcontractor_id INTEGER NOT NULL REFERENCES subcontractors(id),
    their_reference TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    received_on TEXT NOT NULL,
    due_on TEXT NOT NULL CHECK (due_on >= received_on),
    status TEXT NOT NULL DEFAULT 'received'
        CHECK (status IN ('received', 'matched', 'disputed',
                          'approved', 'paid', 'rejected')),
    match_variance_cents INTEGER,
    dispute_reason TEXT,
    approved_by TEXT,
    approved_at TEXT,
    paid_on TEXT CHECK (paid_on IS NULL OR paid_on >= received_on),
    rejection_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status != 'approved'
           OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
    CHECK (status != 'paid' OR paid_on IS NOT NULL),
    CHECK (status != 'disputed' OR dispute_reason IS NOT NULL),
    CHECK (status != 'rejected' OR rejection_reason IS NOT NULL)
);
CREATE INDEX idx_sub_invoices_sub ON subcontractor_invoices(subcontractor_id, status);
"""
