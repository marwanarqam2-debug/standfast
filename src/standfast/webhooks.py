"""Webhook subscriptions: who gets told what, and where.

A subscription names a receiver URL, a closed list of event types
and the *name* of the environment variable holding the signing
secret. The secret itself never enters the database, an export or
a log line; dispatch resolves the reference at send time and
refuses to send when it is unset.

Events are derived from the audit trail by
:mod:`standfast.webhook_sync` and delivered only by the explicit
dispatch command in :mod:`standfast.webhook_dispatch`. Nothing in
the domain services calls out to the network: a hire reserved
while the receiver is down still reserves, and the event waits in
the outbox.
"""

from __future__ import annotations

import json
import re
import sqlite3
from urllib.parse import urlsplit

from standfast.errors import ConflictError, ValidationError
from standfast.settings import setting_value
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import require_actor, require_choice, require_text

# Audit action -> public event type. The closed list: a subscription
# can only name these (plus the synthetic webhook.test), so a typo
# fails at subscribe time instead of silently never firing.
EVENT_TYPES: dict[str, str] = {
    "hire.create": "hire.created",
    "hire.reserve": "hire.reserved",
    "hire.dispatch": "hire.dispatched",
    "hire.close": "hire.closed",
    "hire.cancel": "hire.cancelled",
    "quote.create": "quote.created",
    "quote.accept": "quote.accepted",
    "quote.convert": "quote.converted",
    "invoice.issue": "invoice.issued",
    "invoice.payment": "invoice.payment_recorded",
    "delivery.complete": "delivery.completed",
    "job.complete": "job.completed",
    "certification.grant": "certification.granted",
    "intake.accept": "intake.accepted",
    "component_test.record": "component_test.recorded",
    "vehicle_inspection.record": "vehicle_inspection.recorded",
    "service_request.create": "service_request.created",
    "service_request.convert": "service_request.converted",
    "weather.record": "weather.recorded",
    "disposal.award": "disposal_lot.awarded",
    "disposal.settle": "disposal_lot.settled",
}

TEST_EVENT_TYPE = "webhook.test"
SUBSCRIBABLE_EVENT_TYPES: tuple[str, ...] = tuple(sorted(EVENT_TYPES.values()))
SUBSCRIPTION_STATUSES = ("active", "paused")


def list_event_types() -> list[dict[str, str]]:
    """Subscribable event types as rows, for CLI/API listing."""
    return [{"event_type": event_type} for event_type in SUBSCRIBABLE_EVENT_TYPES]


_SECRET_REF_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
MAX_URL_LENGTH = 500


def require_event_types(event_types: list[str] | tuple[str, ...]) -> list[str]:
    """Validate against the closed list; deduplicate, keep order."""
    if not event_types:
        raise ValidationError(
            "at least one event type is required; subscribable types: "
            + ", ".join(SUBSCRIBABLE_EVENT_TYPES),
            code="webhook_event_types_empty",
        )
    cleaned: list[str] = []
    for raw in event_types:
        event_type = raw.strip().lower()
        if event_type not in SUBSCRIBABLE_EVENT_TYPES:
            raise ValidationError(
                f"unknown webhook event type {raw!r}; subscribable types: "
                + ", ".join(SUBSCRIBABLE_EVENT_TYPES),
                code="webhook_event_type_unknown",
            )
        if event_type not in cleaned:
            cleaned.append(event_type)
    return cleaned


def require_webhook_url(url: str) -> str:
    """An http(s) URL with a host and no embedded credentials.

    Credentials in the URL would land in the database and every
    export; signing is the authentication mechanism instead.
    """
    cleaned = require_text(url, field="webhook url", max_length=MAX_URL_LENGTH)
    parts = urlsplit(cleaned)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValidationError(
            f"webhook url must be an http(s) URL with a host: {url!r}",
            code="webhook_url_invalid",
        )
    if parts.username or parts.password:
        raise ValidationError(
            "webhook url must not embed credentials; deliveries are signed instead",
            code="webhook_url_credentials",
        )
    if parts.fragment:
        raise ValidationError("webhook url must not carry a fragment", code="webhook_url_invalid")
    return cleaned


def require_secret_ref(secret_ref: str) -> str:
    """The environment variable name holding the secret, never the secret."""
    cleaned = secret_ref.strip()
    if not _SECRET_REF_PATTERN.match(cleaned):
        raise ValidationError(
            "secret reference must be an environment variable name "
            f"(A-Z, 0-9, underscore, 3-64 chars): {secret_ref!r}",
            code="webhook_secret_ref_invalid",
        )
    return cleaned


def _enrich(row: Row) -> Row:
    row["event_types"] = json.loads(str(row.pop("event_types_json")))
    return row


def subscription_row(conn: sqlite3.Connection, subscription_id: int) -> Row:
    return _enrich(
        require_row(
            conn,
            "SELECT * FROM webhook_subscriptions WHERE id = ?",
            (subscription_id,),
            f"webhook subscription {subscription_id} does not exist",
            code="webhook_subscription_not_found",
        )
    )


def create_subscription(
    db: Database,
    *,
    actor: str,
    name: str,
    url: str,
    event_types: list[str] | tuple[str, ...],
    secret_ref: str,
    max_attempts: int | None = None,
) -> Row:
    """Subscribe a receiver. History is not replayed: the watermark
    starts at the current audit head."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="subscription name", max_length=100)
    clean_url = require_webhook_url(url)
    clean_types = require_event_types(event_types)
    clean_ref = require_secret_ref(secret_ref)
    if max_attempts is None:
        max_attempts = int(setting_value(db, "webhooks.default_max_attempts"))
    if not 1 <= max_attempts <= 10:
        raise ValidationError(
            f"max attempts must be 1-10: {max_attempts}", code="webhook_max_attempts_invalid"
        )
    with db.transaction() as conn:
        existing = fetch_one(
            conn, "SELECT id FROM webhook_subscriptions WHERE name = ?", (clean_name,)
        )
        if existing is not None:
            raise ConflictError(
                f"webhook subscription {clean_name!r} already exists",
                code="webhook_subscription_exists",
            )
        head = fetch_one(conn, "SELECT COALESCE(MAX(id), 0) AS head FROM audit_log")
        cursor = conn.execute(
            "INSERT INTO webhook_subscriptions (name, url, event_types_json, secret_ref,"
            " max_attempts, last_audit_id, created_by, created_at, updated_by, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                clean_url,
                json.dumps(clean_types),
                clean_ref,
                max_attempts,
                int(head["head"]) if head else 0,
                actor,
                db.now_iso(),
                actor,
                db.now_iso(),
            ),
        )
        subscription_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "webhook.subscription_create",
            "webhook_subscription",
            subscription_id,
            {"name": clean_name, "url": clean_url, "event_types": clean_types},
        )
        return subscription_row(conn, subscription_id)


def get_subscription(db: Database, subscription_id: int) -> Row:
    with db.read() as conn:
        return subscription_row(conn, subscription_id)


def list_subscriptions(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, SUBSCRIPTION_STATUSES, field="subscription status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.*, (SELECT COUNT(*) FROM webhook_events e"
            "   WHERE e.subscription_id = s.id AND e.status = 'queued') AS queued_events,"
            " (SELECT COUNT(*) FROM webhook_events e"
            "   WHERE e.subscription_id = s.id AND e.status = 'dead') AS dead_events"
            " FROM webhook_subscriptions s WHERE (? IS NULL OR s.status = ?) ORDER BY s.id",
            (status, status),
        )
    return [_enrich(row) for row in rows]


def set_subscription_status(db: Database, *, actor: str, subscription_id: int, status: str) -> Row:
    """Pause or resume. Resuming jumps the watermark to the audit
    head: events missed while paused are not replayed."""
    actor = require_actor(actor)
    clean_status = require_choice(status, SUBSCRIPTION_STATUSES, field="subscription status")
    with db.transaction() as conn:
        current = subscription_row(conn, subscription_id)
        if current["status"] == clean_status:
            raise ConflictError(
                f"webhook subscription {current['name']!r} is already {clean_status}",
                code="webhook_subscription_status_unchanged",
            )
        if clean_status == "active":
            conn.execute(
                "UPDATE webhook_subscriptions SET status = 'active',"
                " last_audit_id = (SELECT COALESCE(MAX(id), 0) FROM audit_log),"
                " updated_by = ?, updated_at = ? WHERE id = ?",
                (actor, db.now_iso(), subscription_id),
            )
        else:
            conn.execute(
                "UPDATE webhook_subscriptions SET status = 'paused',"
                " updated_by = ?, updated_at = ? WHERE id = ?",
                (actor, db.now_iso(), subscription_id),
            )
        db.audit(
            conn,
            actor,
            "webhook.subscription_status",
            "webhook_subscription",
            subscription_id,
            {"name": current["name"], "status": clean_status},
        )
        return subscription_row(conn, subscription_id)


def update_subscription(
    db: Database,
    *,
    actor: str,
    subscription_id: int,
    url: str | None = None,
    event_types: list[str] | tuple[str, ...] | None = None,
    secret_ref: str | None = None,
    max_attempts: int | None = None,
) -> Row:
    """Change receiver details; queued events keep their payloads and
    are delivered to the new URL under the new secret reference."""
    actor = require_actor(actor)
    if url is None and event_types is None and secret_ref is None and max_attempts is None:
        raise ValidationError("nothing to update", code="webhook_update_empty")
    clean_url = require_webhook_url(url) if url is not None else None
    clean_types = require_event_types(event_types) if event_types is not None else None
    clean_ref = require_secret_ref(secret_ref) if secret_ref is not None else None
    if max_attempts is not None and not 1 <= max_attempts <= 10:
        raise ValidationError(
            f"max attempts must be 1-10: {max_attempts}", code="webhook_max_attempts_invalid"
        )
    with db.transaction() as conn:
        current = subscription_row(conn, subscription_id)
        conn.execute(
            "UPDATE webhook_subscriptions SET url = COALESCE(?, url),"
            " event_types_json = COALESCE(?, event_types_json),"
            " secret_ref = COALESCE(?, secret_ref),"
            " max_attempts = COALESCE(?, max_attempts),"
            " updated_by = ?, updated_at = ? WHERE id = ?",
            (
                clean_url,
                json.dumps(clean_types) if clean_types is not None else None,
                clean_ref,
                max_attempts,
                actor,
                db.now_iso(),
                subscription_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "webhook.subscription_update",
            "webhook_subscription",
            subscription_id,
            {
                "name": current["name"],
                "url_changed": clean_url is not None,
                "event_types": clean_types,
                "secret_ref_changed": clean_ref is not None,
                "max_attempts": max_attempts,
            },
        )
        return subscription_row(conn, subscription_id)
