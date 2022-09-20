"""Notification templates and the outbox.

Standfast records that a message is due; it never sends one. A
notification is queued from a template with its variables, rendered
(subject/body filled, variables escaped for HTML), delivered by a
human or an external tool, and marked sent-manually. No provider
credentials live in this database (see SECURITY.md).

Template variables use ``{name}`` placeholders. Rendering refuses
unknown or missing variables rather than sending a half-filled
message, and unused supplied variables are refused too -- a typo in
a variable name is exactly the bug that check catches.
"""

from __future__ import annotations

import html
import json
import sqlite3
from string import Formatter
from typing import Any

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_text,
)

CHANNELS = ("email", "sms", "letter")
NOTIFICATION_STATUSES = ("queued", "rendered", "sent", "cancelled")

DEFAULT_TEMPLATES: tuple[tuple[str, str, str, str], ...] = (
    (
        "invoice_issued",
        "email",
        "Invoice {invoice_reference} from {company_name}",
        "Dear {customer_name},\n\nInvoice {invoice_reference} for "
        "{total} is due on {due_on}.\n\nThank you,\n{company_name}",
    ),
    (
        "invoice_overdue",
        "email",
        "Overdue: invoice {invoice_reference}",
        "Dear {customer_name},\n\nInvoice {invoice_reference} was due "
        "on {due_on} and {balance} remains outstanding. Please arrange "
        "payment or contact us.\n\n{company_name}",
    ),
    (
        "inspection_due",
        "email",
        "Scaffold inspection due for hire {hire_reference}",
        "Dear {customer_name},\n\nThe next statutory inspection for "
        "hire {hire_reference} is due on {next_due_date}.\n\n{company_name}",
    ),
    (
        "quote_expiring",
        "email",
        "Quote {quote_reference} expires {valid_until}",
        "Dear {customer_name},\n\nQuote {quote_reference} is valid "
        "until {valid_until}.\n\n{company_name}",
    ),
    (
        "delivery_scheduled",
        "email",
        "{kind} {delivery_reference} scheduled {scheduled_date}",
        "Dear {customer_name},\n\nYour {kind} {delivery_reference} is "
        "scheduled for {scheduled_date} between {window_start} and "
        "{window_end}.\n\n{company_name}",
    ),
)


def template_variables(subject: str, body: str) -> set[str]:
    names: set[str] = set()
    for text in (subject, body):
        for _literal, field, _spec, _conv in Formatter().parse(text):
            if field is not None:
                if not field.isidentifier():
                    raise ValidationError(
                        f"template variable {field!r} is not a plain name",
                        code="template_variable_invalid",
                    )
                names.add(field)
    return names


def render_template(
    subject: str, body: str, variables: dict[str, Any], *, escape_html: bool = False
) -> tuple[str, str]:
    """Fill ``{name}`` placeholders; refuse missing or unused variables."""
    needed = template_variables(subject, body)
    missing = sorted(needed - variables.keys())
    if missing:
        raise ValidationError(
            f"missing template variable(s): {', '.join(missing)}",
            code="template_variable_missing",
        )
    unused = sorted(variables.keys() - needed)
    if unused:
        raise ValidationError(
            f"unused template variable(s): {', '.join(unused)}",
            code="template_variable_unused",
        )
    values = {
        name: html.escape(str(value), quote=True) if escape_html else str(value)
        for name, value in variables.items()
    }
    return subject.format_map(values), body.format_map(values)


def create_template(
    db: Database,
    *,
    actor: str,
    code: str,
    channel: str = "email",
    subject: str = "",
    body: str,
) -> Row:
    actor = require_actor(actor)
    clean_code = require_text(code, field="template code", max_length=80)
    require_choice(channel, CHANNELS, field="channel")
    clean_body = require_text(body, field="template body", max_length=10000)
    template_variables(subject, clean_body)  # validate placeholders now
    with db.transaction() as conn:
        if fetch_one(conn, "SELECT id FROM notification_templates WHERE code = ?", (clean_code,)):
            raise ConflictError(f"template {clean_code!r} already exists", code="template_exists")
        cursor = conn.execute(
            "INSERT INTO notification_templates (code, channel, subject, body,"
            " created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (clean_code, channel, subject, clean_body, actor, db.now_iso(), db.now_iso()),
        )
        template_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="notification_template.create",
            entity_type="notification_template",
            entity_id=template_id,
            detail={"code": clean_code, "channel": channel},
        )
        row = fetch_one(conn, "SELECT * FROM notification_templates WHERE id = ?", (template_id,))
        assert row is not None
        return row


def install_default_templates(db: Database, *, actor: str) -> Row:
    """Install the standard templates that are missing; idempotent."""
    actor = require_actor(actor)
    installed: list[str] = []
    with db.transaction() as conn:
        for code, channel, subject, body in DEFAULT_TEMPLATES:
            cursor = conn.execute(
                "INSERT INTO notification_templates (code, channel, subject, body,"
                " created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (code) DO NOTHING",
                (code, channel, subject, body, actor, db.now_iso(), db.now_iso()),
            )
            if cursor.rowcount:
                installed.append(code)
        if installed:
            db.audit(
                conn,
                actor=actor,
                action="notification_template.install_defaults",
                entity_type="notification_template",
                entity_id=None,
                detail={"installed": installed},
            )
    return {"installed": installed, "templates": list_templates(db)}


def list_templates(db: Database, *, status: str | None = None) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM notification_templates WHERE (? IS NULL OR status = ?) ORDER BY code",
            (status, status),
        )


def retire_template(db: Database, *, actor: str, code: str) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        cursor = conn.execute(
            "UPDATE notification_templates SET status = 'retired', updated_at = ?"
            " WHERE code = ? AND status = 'active'",
            (db.now_iso(), code),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"active template {code!r} does not exist", code="template_not_found"
            )
        db.audit(
            conn,
            actor=actor,
            action="notification_template.retire",
            entity_type="notification_template",
            entity_id=None,
            detail={"code": code},
        )
        row = fetch_one(conn, "SELECT * FROM notification_templates WHERE code = ?", (code,))
        assert row is not None
        return row


def _notification_row(conn: sqlite3.Connection, notification_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM notifications WHERE id = ?", (notification_id,))
    if row is None:
        raise NotFoundError(
            f"notification {notification_id} does not exist", code="notification_not_found"
        )
    row["variables"] = json.loads(str(row["variables_json"]))
    return row


def queue_notification(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    template_code: str,
    customer_id: int | None,
    recipient: str | None,
    channel: str,
    variables: dict[str, Any],
    dedupe_key: str | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    due_on: str | None = None,
) -> Row | None:
    """Queue inside the caller's transaction; ``None`` if deduped.

    The template must exist and be active, and the variables must
    exactly fill it -- checked at queue time, not discovered when
    someone tries to send.
    """
    template = fetch_one(
        conn,
        "SELECT * FROM notification_templates WHERE code = ? AND status = 'active'",
        (template_code,),
    )
    if template is None:
        raise NotFoundError(
            f"active template {template_code!r} does not exist; install the defaults or create it",
            code="template_not_found",
        )
    render_template(str(template["subject"]), str(template["body"]), variables)
    cursor = conn.execute(
        "INSERT INTO notifications (template_code, channel, customer_id, recipient,"
        " variables_json, dedupe_key, entity_type, entity_id, due_on, created_by,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (dedupe_key) DO NOTHING",
        (
            template_code,
            channel,
            customer_id,
            recipient,
            json.dumps(variables, sort_keys=True),
            dedupe_key,
            entity_type,
            entity_id,
            due_on,
            actor,
            db.now_iso(),
        ),
    )
    if cursor.rowcount == 0:
        return None
    notification_id = int(cursor.lastrowid or 0)
    db.audit(
        conn,
        actor=actor,
        action="notification.queue",
        entity_type="notification",
        entity_id=notification_id,
        detail={"template_code": template_code, "channel": channel, "dedupe_key": dedupe_key},
    )
    return _notification_row(conn, notification_id)


def render_notification(
    db: Database, *, actor: str, notification_id: int, escape_html: bool = False
) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = _notification_row(conn, notification_id)
        if row["status"] not in ("queued", "rendered"):
            raise StateError(
                f"notification {notification_id} is {row['status']} and cannot render",
                code="notification_render_locked",
            )
        template = fetch_one(
            conn, "SELECT * FROM notification_templates WHERE code = ?", (row["template_code"],)
        )
        assert template is not None
        subject, body = render_template(
            str(template["subject"]),
            str(template["body"]),
            dict(row["variables"]),
            escape_html=escape_html,
        )
        conn.execute(
            "UPDATE notifications SET subject = ?, body = ?, status = 'rendered',"
            " rendered_at = ? WHERE id = ?",
            (subject, body, db.now_iso(), notification_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="notification.render",
            entity_type="notification",
            entity_id=notification_id,
            detail={"template_code": row["template_code"]},
        )
        return _notification_row(conn, notification_id)


def mark_sent(db: Database, *, actor: str, notification_id: int) -> Row:
    """Record that a human/external tool delivered this notification."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = _notification_row(conn, notification_id)
        if row["status"] != "rendered":
            raise StateError(
                f"notification {notification_id} is {row['status']}; render it "
                "before marking it sent",
                code="notification_not_rendered",
            )
        conn.execute(
            "UPDATE notifications SET status = 'sent', sent_at = ?, sent_by = ? WHERE id = ?",
            (db.now_iso(), actor, notification_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="notification.sent",
            entity_type="notification",
            entity_id=notification_id,
            detail={"template_code": row["template_code"], "channel": row["channel"]},
        )
        return _notification_row(conn, notification_id)


def cancel_notification(db: Database, *, actor: str, notification_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reason")
    with db.transaction() as conn:
        row = _notification_row(conn, notification_id)
        if row["status"] in ("sent", "cancelled"):
            raise StateError(
                f"notification {notification_id} is {row['status']} and cannot cancel",
                code="notification_cancel_locked",
            )
        conn.execute(
            "UPDATE notifications SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (clean_reason, notification_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="notification.cancel",
            entity_type="notification",
            entity_id=notification_id,
            detail={"reason": clean_reason},
        )
        return _notification_row(conn, notification_id)


def get_notification(db: Database, notification_id: int) -> Row:
    with db.read() as conn:
        return _notification_row(conn, notification_id)


def list_notifications(
    db: Database, *, status: str | None = None, customer_id: int | None = None
) -> list[Row]:
    if status is not None:
        require_choice(status, NOTIFICATION_STATUSES, field="notification status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT n.*, c.name AS customer_name FROM notifications n"
            " LEFT JOIN customers c ON c.id = n.customer_id"
            " WHERE (? IS NULL OR n.status = ?)"
            " AND (? IS NULL OR n.customer_id = ?) ORDER BY n.id",
            (status, status, customer_id, customer_id),
        )
    for row in rows:
        row["variables"] = json.loads(str(row["variables_json"]))
    return rows


def set_contact_preferences(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    contact_channel: str | None = None,
    notifications_opt_out: bool | None = None,
) -> Row:
    actor = require_actor(actor)
    if contact_channel is not None:
        require_choice(contact_channel, CHANNELS, field="contact channel")
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        conn.execute(
            "UPDATE customers SET contact_channel = COALESCE(?, contact_channel),"
            " notifications_opt_out = COALESCE(?, notifications_opt_out) WHERE id = ?",
            (
                contact_channel,
                None if notifications_opt_out is None else int(notifications_opt_out),
                customer_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="customer.contact_preferences",
            entity_type="customer",
            entity_id=customer_id,
            detail={
                "contact_channel": contact_channel,
                "notifications_opt_out": notifications_opt_out,
            },
        )
        row = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        assert row is not None
        return row


def recipient_for(customer: Row, channel: str) -> str | None:
    """Where a channel message goes, or ``None`` if unrecorded."""
    if channel == "email":
        value = customer.get("email")
    elif channel == "sms":
        value = customer.get("phone")
    else:
        value = customer.get("address")
    text = optional_text(str(value) if value is not None else None, field="recipient")
    return text


def update_template(
    db: Database,
    *,
    actor: str,
    code: str,
    subject: str | None = None,
    body: str | None = None,
    channel: str | None = None,
) -> Row:
    """Edit an active template; queued notifications keep their variables.

    A queued notification renders against the template as it stands
    at render time, so editing a template to need new variables can
    strand queued rows -- rendering then refuses loudly with the
    missing variable named, rather than sending a half-filled text.
    """
    actor = require_actor(actor)
    if subject is None and body is None and channel is None:
        raise ValidationError("nothing to update", code="template_update_empty")
    if channel is not None:
        require_choice(channel, CHANNELS, field="channel")
    with db.transaction() as conn:
        template = fetch_one(
            conn,
            "SELECT * FROM notification_templates WHERE code = ? AND status = 'active'",
            (code,),
        )
        if template is None:
            raise NotFoundError(
                f"active template {code!r} does not exist", code="template_not_found"
            )
        new_subject = subject if subject is not None else str(template["subject"])
        new_body = (
            require_text(body, field="template body", max_length=10000)
            if body is not None
            else str(template["body"])
        )
        template_variables(new_subject, new_body)
        conn.execute(
            "UPDATE notification_templates SET subject = ?, body = ?,"
            " channel = COALESCE(?, channel), updated_at = ? WHERE id = ?",
            (new_subject, new_body, channel, db.now_iso(), template["id"]),
        )
        db.audit(
            conn,
            actor=actor,
            action="notification_template.update",
            entity_type="notification_template",
            entity_id=int(template["id"]),
            detail={"code": code},
        )
        row = fetch_one(
            conn, "SELECT * FROM notification_templates WHERE id = ?", (template["id"],)
        )
        assert row is not None
        return row


def queue_manual_notification(
    db: Database,
    *,
    actor: str,
    template_code: str,
    customer_id: int,
    variables: dict[str, Any],
) -> Row:
    """Queue one notification by hand for a customer.

    Contact preferences still apply: an opted-out customer is a
    conflict, and a missing recipient for the preferred channel is
    refused rather than queued to nowhere.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        if int(customer["notifications_opt_out"]):
            raise ConflictError(
                f"customer {customer_id} has opted out of notifications",
                code="customer_opted_out",
            )
        channel = str(customer["contact_channel"])
        recipient = recipient_for(customer, channel)
        if recipient is None:
            raise ConflictError(
                f"customer {customer_id} has no recorded {channel} recipient",
                code="customer_no_recipient",
            )
        queued = queue_notification(
            conn,
            db,
            actor=actor,
            template_code=template_code,
            customer_id=customer_id,
            recipient=recipient,
            channel=channel,
            variables=variables,
        )
        assert queued is not None  # no dedupe key, so never deduped
        return queued
