"""Derive webhook events from the audit trail.

Every domain mutation already writes an audit row in the same
transaction as the change, so the audit trail is the one complete,
ordered record of what happened. Sync walks it once per active
subscription from that subscription's watermark, queues an event
for each subscribed action, and advances the watermark -- in one
transaction, so a crash cannot queue an event twice or skip one.
The unique index on (subscription_id, audit_id) is the backstop.

Sync itself is audited, but its own audit rows use actions outside
the subscribable map, so sync never feeds itself.
"""

from __future__ import annotations

import json
import sqlite3

from standfast.errors import ValidationError
from standfast.store import Database, Row, fetch_all, require_row
from standfast.validate import require_actor, require_choice
from standfast.webhooks import EVENT_TYPES, TEST_EVENT_TYPE, subscription_row


def _payload(audit: Row, event_type: str) -> str:
    try:
        detail = json.loads(str(audit["detail"]))
    except ValueError:
        detail = {}
    return json.dumps(
        {
            "event": event_type,
            "occurred_at": audit["created_at"],
            "actor": audit["actor"],
            "entity": {"type": audit["entity_type"], "id": audit["entity_id"]},
            "detail": detail,
        },
        sort_keys=True,
    )


def _sync_subscription(conn: sqlite3.Connection, db: Database, subscription: Row) -> int:
    wanted = {
        action: event_type
        for action, event_type in EVENT_TYPES.items()
        if event_type in subscription["event_types"]
    }
    rows = fetch_all(
        conn,
        "SELECT * FROM audit_log WHERE id > ? ORDER BY id",
        (int(subscription["last_audit_id"]),),
    )
    queued = 0
    for audit in rows:
        event_type = wanted.get(str(audit["action"]))
        if event_type is None:
            continue
        conn.execute(
            "INSERT INTO webhook_events (subscription_id, audit_id, event_type, entity_type,"
            " entity_id, payload_json, next_attempt_at, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(subscription["id"]),
                int(audit["id"]),
                event_type,
                audit["entity_type"],
                audit["entity_id"],
                _payload(audit, event_type),
                db.now_iso(),
                db.now_iso(),
            ),
        )
        queued += 1
    if rows:
        conn.execute(
            "UPDATE webhook_subscriptions SET last_audit_id = ? WHERE id = ?",
            (int(rows[-1]["id"]), int(subscription["id"])),
        )
    return queued


def sync_webhooks(db: Database, *, actor: str) -> Row:
    """Queue events for every active subscription; report per name."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        subscriptions = fetch_all(
            conn, "SELECT * FROM webhook_subscriptions WHERE status = 'active' ORDER BY id"
        )
        per_subscription: list[Row] = []
        total = 0
        for raw in subscriptions:
            subscription = subscription_row(conn, int(raw["id"]))
            queued = _sync_subscription(conn, db, subscription)
            total += queued
            per_subscription.append(
                {"subscription_id": int(raw["id"]), "name": raw["name"], "queued": queued}
            )
        db.audit(
            conn,
            actor=actor,
            action="webhook.sync",
            entity_type="webhook_subscription",
            entity_id=None,
            detail={"queued": total},
        )
        return {"queued": total, "subscriptions": per_subscription}


def queue_test_event(db: Database, *, actor: str, subscription_id: int) -> Row:
    """Queue a synthetic ``webhook.test`` event to prove the pipe."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        subscription = subscription_row(conn, subscription_id)
        payload = json.dumps(
            {
                "event": TEST_EVENT_TYPE,
                "occurred_at": db.now_iso(),
                "actor": actor,
                "entity": {"type": "webhook_subscription", "id": subscription_id},
                "detail": {"name": subscription["name"]},
            },
            sort_keys=True,
        )
        cursor = conn.execute(
            "INSERT INTO webhook_events (subscription_id, event_type, entity_type, entity_id,"
            " payload_json, next_attempt_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                subscription_id,
                TEST_EVENT_TYPE,
                "webhook_subscription",
                subscription_id,
                payload,
                db.now_iso(),
                db.now_iso(),
            ),
        )
        event_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="webhook.test_queue",
            entity_type="webhook_event",
            entity_id=event_id,
            detail={"subscription": subscription["name"]},
        )
        return event_row(conn, event_id)


def event_row(conn: sqlite3.Connection, event_id: int) -> Row:
    row = require_row(
        conn,
        "SELECT e.*, s.name AS subscription_name, s.url AS subscription_url"
        " FROM webhook_events e JOIN webhook_subscriptions s ON s.id = e.subscription_id"
        " WHERE e.id = ?",
        (event_id,),
        f"webhook event {event_id} does not exist",
        code="webhook_event_not_found",
    )
    row["payload"] = json.loads(str(row.pop("payload_json")))
    return row


def get_event(db: Database, event_id: int) -> Row:
    with db.read() as conn:
        row = event_row(conn, event_id)
        row["attempts_detail"] = fetch_all(
            conn,
            "SELECT * FROM webhook_attempts WHERE event_id = ? ORDER BY attempt_number",
            (event_id,),
        )
        return row


def list_events(
    db: Database,
    *,
    status: str | None = None,
    subscription_id: int | None = None,
    limit: int = 100,
) -> list[Row]:
    if status is not None:
        status = require_choice(
            status, ("queued", "delivered", "dead", "cancelled"), field="event status"
        )
    if not 1 <= limit <= 1000:
        raise ValidationError(f"limit must be 1-1000: {limit}", code="limit_invalid")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT e.*, s.name AS subscription_name FROM webhook_events e"
            " JOIN webhook_subscriptions s ON s.id = e.subscription_id"
            " WHERE (? IS NULL OR e.status = ?)"
            " AND (? IS NULL OR e.subscription_id = ?) ORDER BY e.id DESC LIMIT ?",
            (status, status, subscription_id, subscription_id, limit),
        )
    for row in rows:
        row["payload"] = json.loads(str(row.pop("payload_json")))
    return rows
