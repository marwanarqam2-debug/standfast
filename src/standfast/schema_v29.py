"""Migration 29: EDI-style order intake.

Framework customers and buying groups send orders as files, not
phone calls. A batch is one received file (source, format, name and
SHA-256 of the exact bytes, so a re-sent file is recognisable); an
order is one hire or quote request inside it, carrying the sender's
idempotency key. The key is unique across every batch ever
received: the same order arriving twice -- the classic EDI retry --
is recorded as a duplicate and never accepted twice. An order that
arrived invalid does not claim its key: the sender may correct the
file and resend under the same key, and only a valid order claims it.

Orders are stored even when invalid, with their validation errors,
so the answer to "what happened to our file?" is in the database,
not in somebody's memory of a terminal scrollback. Acceptance is a
separate, explicit step that creates the draft hire or quote and
links it; rejection records a reason. Nothing in intake reserves
stock or sends anything anywhere.
"""

from __future__ import annotations

MIGRATION_29 = """
CREATE TABLE intake_batches (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    source_name TEXT NOT NULL,
    format TEXT NOT NULL CHECK (format IN ('csv', 'json')),
    file_name TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    order_count INTEGER NOT NULL CHECK (order_count >= 0),
    valid_count INTEGER NOT NULL CHECK (valid_count >= 0),
    invalid_count INTEGER NOT NULL CHECK (invalid_count >= 0),
    duplicate_count INTEGER NOT NULL CHECK (duplicate_count >= 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE intake_orders (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES intake_batches(id),
    row_number INTEGER NOT NULL CHECK (row_number >= 1),
    idempotency_key TEXT NOT NULL,
    kind TEXT CHECK (kind IN ('hire', 'quote')),
    customer_id INTEGER REFERENCES customers(id),
    customer_name TEXT,
    site_id INTEGER REFERENCES sites(id),
    start_date TEXT,
    end_date TEXT,
    valid_until TEXT,
    deposit_cents INTEGER CHECK (deposit_cents IS NULL OR deposit_cents >= 0),
    notes TEXT,
    status TEXT NOT NULL
        CHECK (status IN ('pending', 'accepted', 'rejected', 'duplicate', 'invalid')),
    errors_json TEXT NOT NULL DEFAULT '[]',
    payload_json TEXT NOT NULL,
    hire_id INTEGER REFERENCES hires(id),
    quote_id INTEGER REFERENCES quotes(id),
    reject_reason TEXT,
    decided_by TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL,
    CHECK (status != 'accepted' OR hire_id IS NOT NULL OR quote_id IS NOT NULL),
    CHECK (status != 'rejected' OR reject_reason IS NOT NULL),
    CHECK (hire_id IS NULL OR quote_id IS NULL)
);
CREATE UNIQUE INDEX idx_intake_orders_key_live
    ON intake_orders(idempotency_key)
    WHERE status IN ('pending', 'accepted', 'rejected');
CREATE INDEX idx_intake_orders_batch ON intake_orders(batch_id, row_number);
CREATE INDEX idx_intake_orders_status ON intake_orders(status, created_at);
CREATE TABLE intake_order_lines (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES intake_orders(id),
    sku TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    weekly_rate_cents INTEGER
        CHECK (weekly_rate_cents IS NULL OR weekly_rate_cents >= 0)
);
CREATE INDEX idx_intake_lines_order ON intake_order_lines(order_id);
"""
