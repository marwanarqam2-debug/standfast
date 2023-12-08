"""Webhook delivery: signed, retried with backoff, dead-lettered.

Delivery happens only here, only when an operator runs
``webhook dispatch``. Each attempt POSTs the stored payload bytes
verbatim with headers:

* ``X-Standfast-Event``: the event type.
* ``X-Standfast-Delivery``: the event id (receivers deduplicate on it;
  delivery is at-least-once).
* ``X-Standfast-Signature``: ``t=<unix seconds>,v1=<hex>`` where the
  hex is HMAC-SHA256 of ``"<t>.<body>"`` under the subscription's
  secret, resolved from the environment variable named by its
  ``secret_ref``. The secret is never stored or logged; a missing
  variable refuses the whole dispatch run before anything is sent,
  rather than burning attempts.

A 2xx response delivers. Anything else records the attempt and
reschedules with exponential backoff (60s doubling, capped at an
hour); exhausting ``max_attempts`` dead-letters the event for a
human to inspect and ``webhook retry``.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone

from standfast.errors import ConflictError, ValidationError
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor, require_text
from standfast.webhook_sync import event_row

# (url, body, headers, timeout_seconds) -> (http_status, response_excerpt)
Transport = Callable[[str, bytes, Mapping[str, str], float], tuple[int, str]]

MAX_BACKOFF_SECONDS = 3600
BASE_BACKOFF_SECONDS = 60
DEFAULT_TIMEOUT_SECONDS = 10.0
EXCERPT_LIMIT = 500


def backoff_seconds(attempt: int) -> int:
    """Delay after failed attempt ``attempt`` (1-based): 60, 120, 240..."""
    if attempt < 1:
        raise ValidationError(f"attempt must be positive: {attempt}", code="attempt_invalid")
    return min(MAX_BACKOFF_SECONDS, BASE_BACKOFF_SECONDS * 2 ** (attempt - 1))


def sign_payload(secret: str, body: bytes, *, timestamp: int) -> str:
    """The ``X-Standfast-Signature`` header value for ``body``."""
    signed = f"{timestamp}.".encode() + body
    digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_signature(
    secret: str, body: bytes, header: str, *, tolerance_seconds: int = 300, now: int | None = None
) -> bool:
    """Receiver-side check, documented for integrators and used in tests."""
    parts = dict(part.split("=", 1) for part in header.split(",") if "=" in part)
    try:
        timestamp = int(parts["t"])
        presented = parts["v1"]
    except (KeyError, ValueError):
        return False
    current = now if now is not None else int(datetime.now(timezone.utc).timestamp())
    if abs(current - timestamp) > tolerance_seconds:
        return False
    expected = sign_payload(secret, body, timestamp=timestamp).split("v1=", 1)[1]
    return hmac.compare_digest(expected, presented)


def _urllib_transport(
    url: str, body: bytes, headers: Mapping[str, str], timeout: float
) -> tuple[int, str]:
    # Scheme was validated http(s) at subscribe time (require_webhook_url).
    request = urllib.request.Request(  # noqa: S310
        url, data=body, method="POST", headers=dict(headers)
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            excerpt = response.read(EXCERPT_LIMIT).decode("utf-8", "replace")
            return int(response.status), excerpt
    except urllib.error.HTTPError as exc:
        excerpt = exc.read(EXCERPT_LIMIT).decode("utf-8", "replace")
        return int(exc.code), excerpt


def _resolve_secrets(events: list[Row], environ: Mapping[str, str]) -> dict[int, str]:
    secrets: dict[int, str] = {}
    missing: list[str] = []
    for event in events:
        subscription_id = int(event["subscription_id"])
        if subscription_id in secrets:
            continue
        ref = str(event["secret_ref"])
        secret = environ.get(ref, "")
        if not secret:
            if ref not in missing:
                missing.append(ref)
        else:
            secrets[subscription_id] = secret
    if missing:
        raise ValidationError(
            "webhook secret environment variable(s) not set: "
            + ", ".join(sorted(missing))
            + "; nothing was sent",
            code="webhook_secret_missing",
        )
    return secrets


def _record_attempt(
    conn: sqlite3.Connection,
    db: Database,
    *,
    event: Row,
    outcome: str,
    http_status: int | None,
    error: str | None,
    excerpt: str | None,
    now: datetime,
) -> str:
    """Write the attempt row and move the event; returns its new status."""
    count_row = conn.execute(
        "SELECT COUNT(*) FROM webhook_attempts WHERE event_id = ?", (int(event["id"]),)
    ).fetchone()
    attempt_number = int(count_row[0]) + 1
    conn.execute(
        "INSERT INTO webhook_attempts (event_id, attempt_number, attempted_at, outcome,"
        " http_status, error, response_excerpt) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            int(event["id"]),
            attempt_number,
            now.astimezone(timezone.utc).isoformat(timespec="seconds"),
            outcome,
            http_status,
            error,
            excerpt[:EXCERPT_LIMIT] if excerpt else None,
        ),
    )
    if outcome == "delivered":
        conn.execute(
            "UPDATE webhook_events SET status = 'delivered', attempts = attempts + 1,"
            " delivered_at = ?, last_error = NULL WHERE id = ?",
            (now.astimezone(timezone.utc).isoformat(timespec="seconds"), int(event["id"])),
        )
        return "delivered"
    attempts = int(event["attempts"]) + 1
    if attempts >= int(event["max_attempts"]):
        conn.execute(
            "UPDATE webhook_events SET status = 'dead', attempts = ?, last_error = ? WHERE id = ?",
            (attempts, error, int(event["id"])),
        )
        return "dead"
    next_attempt = now + timedelta(seconds=backoff_seconds(attempts))
    conn.execute(
        "UPDATE webhook_events SET attempts = ?, last_error = ?, next_attempt_at = ? WHERE id = ?",
        (
            attempts,
            error,
            next_attempt.astimezone(timezone.utc).isoformat(timespec="seconds"),
            int(event["id"]),
        ),
    )
    return "queued"


def dispatch_webhooks(
    db: Database,
    *,
    actor: str,
    limit: int = 50,
    now: datetime | None = None,
    transport: Transport | None = None,
    environ: Mapping[str, str] | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> Row:
    """Attempt every due queued event once, oldest first.

    Network calls happen outside any database transaction; each
    outcome is then recorded in its own transaction, re-checking
    the event is still queued so a concurrent cancel wins.
    """
    actor = require_actor(actor)
    if not 1 <= limit <= 500:
        raise ValidationError(f"limit must be 1-500: {limit}", code="limit_invalid")
    moment = now or datetime.now(timezone.utc)
    send = transport or _urllib_transport
    env = environ if environ is not None else os.environ
    with db.read() as conn:
        due = fetch_all(
            conn,
            "SELECT e.*, s.url, s.secret_ref, s.max_attempts, s.name AS subscription_name"
            " FROM webhook_events e JOIN webhook_subscriptions s ON s.id = e.subscription_id"
            " WHERE e.status = 'queued' AND s.status = 'active' AND e.next_attempt_at <= ?"
            " ORDER BY e.id LIMIT ?",
            (moment.astimezone(timezone.utc).isoformat(timespec="seconds"), limit),
        )
    secrets = _resolve_secrets(due, env)
    results: list[Row] = []
    for event in due:
        body = str(event["payload_json"]).encode()
        timestamp = int(moment.timestamp())
        headers = {
            "Content-Type": "application/json",
            "X-Standfast-Event": str(event["event_type"]),
            "X-Standfast-Delivery": str(event["id"]),
            "X-Standfast-Signature": sign_payload(
                secrets[int(event["subscription_id"])], body, timestamp=timestamp
            ),
        }
        http_status: int | None = None
        excerpt: str | None = None
        error: str | None = None
        try:
            http_status, excerpt = send(str(event["url"]), body, headers, timeout_seconds)
            if not 200 <= http_status < 300:
                error = f"receiver answered HTTP {http_status}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            error = f"delivery failed: {exc}"
        outcome = "delivered" if error is None else "failed"
        with db.transaction() as conn:
            current = event_row(conn, int(event["id"]))
            if current["status"] != "queued":
                results.append({"event_id": int(event["id"]), "outcome": "skipped"})
                continue
            new_status = _record_attempt(
                conn,
                db,
                event=event,
                outcome=outcome,
                http_status=http_status,
                error=error,
                excerpt=excerpt,
                now=moment,
            )
            db.audit(
                conn,
                actor=actor,
                action="webhook.dispatch",
                entity_type="webhook_event",
                entity_id=int(event["id"]),
                detail={
                    "subscription": event["subscription_name"],
                    "event_type": event["event_type"],
                    "outcome": outcome,
                    "http_status": http_status,
                    "status": new_status,
                },
            )
            results.append(
                {
                    "event_id": int(event["id"]),
                    "outcome": outcome,
                    "http_status": http_status,
                    "status": new_status,
                    "error": error,
                }
            )
    return {
        "attempted": len(results),
        "delivered": sum(1 for r in results if r["outcome"] == "delivered"),
        "failed": sum(1 for r in results if r["outcome"] == "failed"),
        "dead": sum(1 for r in results if r.get("status") == "dead"),
        "results": results,
    }


def retry_event(db: Database, *, actor: str, event_id: int) -> Row:
    """Requeue a dead-lettered event with a fresh attempt budget.

    Attempt history is kept; numbering continues from it."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        event = event_row(conn, event_id)
        if event["status"] != "dead":
            raise ConflictError(
                f"webhook event {event_id} is {event['status']}; only dead events retry",
                code="webhook_event_not_dead",
            )
        conn.execute(
            "UPDATE webhook_events SET status = 'queued', attempts = 0, last_error = NULL,"
            " next_attempt_at = ? WHERE id = ?",
            (db.now_iso(), event_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="webhook.retry",
            entity_type="webhook_event",
            entity_id=event_id,
            detail={"event_type": event["event_type"]},
        )
        return event_row(conn, event_id)


def cancel_event(db: Database, *, actor: str, event_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        event = event_row(conn, event_id)
        if event["status"] not in ("queued", "dead"):
            raise ConflictError(
                f"webhook event {event_id} is {event['status']} and cannot be cancelled",
                code="webhook_event_not_cancellable",
            )
        conn.execute(
            "UPDATE webhook_events SET status = 'cancelled', last_error = ? WHERE id = ?",
            (f"cancelled: {clean_reason}", event_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="webhook.cancel",
            entity_type="webhook_event",
            entity_id=event_id,
            detail={"event_type": event["event_type"], "reason": clean_reason},
        )
        return event_row(conn, event_id)
