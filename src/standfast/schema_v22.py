"""Migration 22: tenders and bid/no-bid checklist items.

A tender is a bid opportunity: a customer, a deadline, an estimated
value in cents and a win probability in basis points. The lifecycle
is draft -> submitted -> won/lost, with withdrawn reachable from
draft or submitted; the schema keeps the dates honest (a decided
tender has a decision date, a lost tender has a reason) so the
win/loss analysis never has to guess. A tender converts to at most
one quote, and only while it is still live or won.

Checklist items are the bid/no-bid criteria, weighted 1-10 and scored
0-5 when assessed. An unscored item is ``score IS NULL`` -- visibly
unassessed, never silently a zero.
"""

from __future__ import annotations

MIGRATION_22 = """
CREATE TABLE tenders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    site_id INTEGER REFERENCES sites(id),
    title TEXT NOT NULL,
    description TEXT,
    deadline_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'submitted', 'won', 'lost', 'withdrawn')),
    estimated_value_cents INTEGER NOT NULL DEFAULT 0
        CHECK (estimated_value_cents >= 0),
    win_probability_bp INTEGER NOT NULL DEFAULT 0
        CHECK (win_probability_bp BETWEEN 0 AND 10000),
    submitted_on TEXT,
    decided_on TEXT,
    loss_reason TEXT,
    converted_quote_id INTEGER UNIQUE REFERENCES quotes(id),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_by TEXT,
    updated_at TEXT,
    CHECK (status NOT IN ('submitted', 'won', 'lost') OR submitted_on IS NOT NULL),
    CHECK (status NOT IN ('won', 'lost') OR decided_on IS NOT NULL),
    CHECK (status != 'lost' OR loss_reason IS NOT NULL),
    CHECK (converted_quote_id IS NULL OR status IN ('draft', 'submitted', 'won')),
    CHECK (decided_on IS NULL OR submitted_on IS NULL OR decided_on >= submitted_on)
);
CREATE INDEX idx_tenders_status ON tenders(status, deadline_date);
CREATE INDEX idx_tenders_customer ON tenders(customer_id, status);
CREATE TABLE tender_checklist_items (
    id INTEGER PRIMARY KEY,
    tender_id INTEGER NOT NULL REFERENCES tenders(id),
    criterion TEXT NOT NULL,
    weight INTEGER NOT NULL CHECK (weight BETWEEN 1 AND 10),
    score INTEGER CHECK (score BETWEEN 0 AND 5),
    notes TEXT,
    scored_by TEXT,
    scored_at TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (tender_id, criterion),
    CHECK ((score IS NULL) = (scored_by IS NULL))
);
CREATE INDEX idx_tender_checklist_tender ON tender_checklist_items(tender_id);
"""
