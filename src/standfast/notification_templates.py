"""Notification templates: defaults, rendering, administration.

Split from :mod:`standfast.notifications` (the outbox) at the
template seam: this module owns what a message says, the outbox
owns that a message is due. Rendering refuses missing or unused
variables, and escapes values for HTML on request.
"""

from __future__ import annotations

import html
from string import Formatter
from typing import Any

from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.notification_template_defaults import DEFAULT_TEMPLATES
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required
from standfast.validate import require_actor, require_choice, require_text

CHANNELS = ("email", "sms", "letter")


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
            actor,
            "notification_template.create",
            "notification_template",
            template_id,
            {"code": clean_code, "channel": channel},
        )
        row = fetch_required(
            conn, "SELECT * FROM notification_templates WHERE id = ?", (template_id,)
        )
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
                actor,
                "notification_template.install_defaults",
                "notification_template",
                None,
                {"installed": installed},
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
            actor,
            "notification_template.retire",
            "notification_template",
            None,
            {"code": code},
        )
        row = fetch_required(conn, "SELECT * FROM notification_templates WHERE code = ?", (code,))
        return row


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
            actor,
            "notification_template.update",
            "notification_template",
            int(template["id"]),
            {"code": code},
        )
        row = fetch_required(
            conn, "SELECT * FROM notification_templates WHERE id = ?", (template["id"],)
        )
        return row
