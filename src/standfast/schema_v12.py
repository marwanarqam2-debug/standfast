"""Migration 12: notification templates and the outbox.

Standfast never sends anything itself: a notification is a record
that a message is due, rendered from a template, which a human (or
an external tool reading the outbox) delivers and then marks
sent-manually. That keeps credentials for mail/SMS providers out of
this database entirely -- see SECURITY.md.

``dedupe_key`` is unique so generator runs (dunning, due reminders)
are idempotent: re-running a generator queues nothing twice.
Customer contact preferences live on the customer: a preferred
channel and an opt-out flag generators must honour.
"""

from __future__ import annotations

MIGRATION_12 = """
CREATE TABLE notification_templates (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL DEFAULT 'email'
        CHECK (channel IN ('email', 'sms', 'letter')),
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'retired')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE notifications (
    id INTEGER PRIMARY KEY,
    template_code TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('email', 'sms', 'letter')),
    customer_id INTEGER REFERENCES customers(id),
    recipient TEXT,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    variables_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'rendered', 'sent', 'cancelled')),
    dedupe_key TEXT UNIQUE,
    entity_type TEXT,
    entity_id INTEGER,
    due_on TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    rendered_at TEXT,
    sent_at TEXT,
    sent_by TEXT,
    cancel_reason TEXT,
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL),
    CHECK (status != 'sent' OR (sent_at IS NOT NULL AND sent_by IS NOT NULL))
);
ALTER TABLE customers ADD COLUMN contact_channel TEXT NOT NULL DEFAULT 'email'
    CHECK (contact_channel IN ('email', 'sms', 'letter'));
ALTER TABLE customers ADD COLUMN notifications_opt_out INTEGER NOT NULL DEFAULT 0
    CHECK (notifications_opt_out IN (0, 1));
CREATE INDEX idx_notifications_status ON notifications(status, due_on);
CREATE INDEX idx_notifications_customer ON notifications(customer_id, status);
CREATE INDEX idx_notifications_entity ON notifications(entity_type, entity_id);
"""
