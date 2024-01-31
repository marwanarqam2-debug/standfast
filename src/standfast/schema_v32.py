"""Migration 32: webhook subscriptions and the delivery outbox.

Webhooks are an outbox, like notifications: domain mutations never
call out to the network. Instead, ``webhook sync`` derives events
from the audit trail (the record every mutation already writes, in
the same transaction) for each active subscription, and only an
explicit ``webhook dispatch`` attempts delivery. A subscription
stores the *name* of the environment variable holding its signing
secret -- never the secret itself -- so exports and backups carry
no credential material.

``last_audit_id`` is the subscription's watermark: sync queues
events for audit rows after it and advances it, so each audit row
queues at most one event per subscription (also enforced by the
unique index). Paused subscriptions miss events: resuming jumps
the watermark to the current audit head rather than flooding the
receiver with history.
"""

from __future__ import annotations

MIGRATION_32 = """
CREATE TABLE webhook_subscriptions (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    event_types_json TEXT NOT NULL,
    secret_ref TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused')),
    max_attempts INTEGER NOT NULL DEFAULT 5
        CHECK (max_attempts BETWEEN 1 AND 10),
    last_audit_id INTEGER NOT NULL DEFAULT 0 CHECK (last_audit_id >= 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE webhook_events (
    id INTEGER PRIMARY KEY,
    subscription_id INTEGER NOT NULL REFERENCES webhook_subscriptions(id),
    audit_id INTEGER REFERENCES audit_log(id),
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id INTEGER,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'delivered', 'dead', 'cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at TEXT NOT NULL,
    last_error TEXT,
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    CHECK ((status = 'delivered') = (delivered_at IS NOT NULL))
);
CREATE UNIQUE INDEX idx_webhook_event_audit_once
    ON webhook_events(subscription_id, audit_id) WHERE audit_id IS NOT NULL;
CREATE INDEX idx_webhook_events_due
    ON webhook_events(status, next_attempt_at, id);
CREATE TABLE webhook_attempts (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES webhook_events(id),
    attempt_number INTEGER NOT NULL CHECK (attempt_number >= 1),
    attempted_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('delivered', 'failed')),
    http_status INTEGER CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    error TEXT,
    response_excerpt TEXT,
    UNIQUE (event_id, attempt_number)
);
CREATE INDEX idx_webhook_attempts_event ON webhook_attempts(event_id, attempt_number);
"""
