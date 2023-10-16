"""CLI commands for notification templates and the outbox.

Nothing here sends: render fills a queued notification, mark-sent
records that a human or external tool delivered it.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    date_or_today,
    make_dispatch,
)
from standfast.errors import ValidationError
from standfast.notification_generators import (
    queue_invoice_issued,
    run_contract_reminders,
    run_credit_reminders,
    run_due_reminders,
    run_dunning,
    run_hp_reminders,
    run_ops_reminders,
    run_policy_reminders,
    run_tender_reminders,
)
from standfast.notification_templates import (
    create_template,
    install_default_templates,
    list_templates,
    retire_template,
    update_template,
)
from standfast.notifications import (
    cancel_notification,
    get_notification,
    list_notifications,
    mark_sent,
    outbox_summary,
    queue_manual_notification,
    render_notification,
    set_contact_preferences,
)

_AS_OF = ("--as-of", {"help": "ISO date, default today"})
_CHANNEL = ("--channel", {"choices": ["email", "sms", "letter"]})
_NOTIFICATION_ID = ("notification_id", {"type": int})

_COMMANDS: tuple[CommandSpec, ...] = (
    ("install-defaults", "install standard templates (idempotent)", ()),
    ("templates", "list templates", (("--status", {"choices": ["active", "retired"]}),)),
    (
        "template-create",
        "create a template",
        (
            ("--code", {"required": True}),
            ("--channel", {"choices": ["email", "sms", "letter"], "default": "email"}),
            ("--subject", {"default": ""}),
            ("--body", {"required": True, "help": "text with {variable} placeholders"}),
        ),
    ),
    (
        "template-update",
        "edit an active template",
        (("code", {}), _CHANNEL, ("--subject", {}), ("--body", {})),
    ),
    ("template-retire", "retire a template", (("code", {}),)),
    ("summary", "outbox counts by status and channel", ()),
    (
        "list",
        "list outbox notifications",
        (
            ("--status", {"choices": ["queued", "rendered", "sent", "cancelled"]}),
            ("--customer-id", {"type": int}),
        ),
    ),
    ("show", "show one notification", (_NOTIFICATION_ID,)),
    (
        "render",
        "fill a queued notification from its template",
        (_NOTIFICATION_ID, ("--escape-html", {"action": "store_true"})),
    ),
    ("mark-sent", "record delivery by a human or external tool", (_NOTIFICATION_ID,)),
    (
        "cancel",
        "cancel a queued/rendered notification",
        (_NOTIFICATION_ID, ("--reason", {"required": True})),
    ),
    (
        "queue",
        "queue one notification by hand",
        (
            ("--template", {"required": True}),
            ("--customer-id", {"type": int, "required": True}),
            ("--variables", {"required": True, "help": "JSON object of template variables"}),
        ),
    ),
    ("invoice-issued", "queue the issued-invoice message", (("invoice_id", {"type": int}),)),
    ("dunning", "queue 7/14/30-day overdue reminders (idempotent)", (_AS_OF,)),
    (
        "due-reminders",
        "queue inspection/quote/delivery reminders",
        (_AS_OF, ("--within-days", {"type": int, "default": 7})),
    ),
    ("contract-reminders", "queue 90/30/7-day contract expiry reminders (idempotent)", (_AS_OF,)),
    (
        "ops-reminders",
        "queue stale timesheet/transfer, subcontractor insurance and cross-hire reminders",
        (_AS_OF,),
    ),
    (
        "credit-reminders",
        "queue credit-watchlist and missing-tag reminders (idempotent)",
        (_AS_OF,),
    ),
    ("hp-reminders", "queue hire-purchase arrears reminders (idempotent)", (_AS_OF,)),
    ("policy-reminders", "queue 90/30/7-day policy expiry reminders (idempotent)", (_AS_OF,)),
    ("tender-reminders", "queue 14/7/1-day tender deadline reminders (idempotent)", (_AS_OF,)),
    (
        "preferences",
        "customer contact preferences",
        (
            ("customer_id", {"type": int}),
            _CHANNEL,
            ("--opt-out", {"action": "store_true", "default": None}),
            ("--opt-in", {"dest": "opt_out", "action": "store_false"}),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(
        sub, "notify", "notification templates and outbox (record only, never sends)", _COMMANDS
    )


def _queue(db: Any, args: Any, actor: Any) -> Any:
    try:
        variables = json.loads(args.variables)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"--variables is not valid JSON: {exc}", code="variables_json_invalid"
        ) from exc
    if not isinstance(variables, dict):
        raise ValidationError("--variables must be a JSON object", code="variables_json_invalid")
    return queue_manual_notification(
        db,
        actor=actor(args),
        template_code=args.template,
        customer_id=args.customer_id,
        variables=variables,
    )


def _reminders(fn: Any) -> Handler:
    def run(db: Any, args: Any, actor: Any) -> Any:
        return fn(db, actor=actor(args), as_of=date_or_today(args.as_of, "as of"))

    return run


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("notify", "install-defaults"): lambda db, args, actor: install_default_templates(
        db, actor=actor(args)
    ),
    ("notify", "templates"): lambda db, args, actor: list_templates(db, status=args.status),
    ("notify", "template-create"): lambda db, args, actor: create_template(
        db,
        actor=actor(args),
        code=args.code,
        channel=args.channel,
        subject=args.subject,
        body=args.body,
    ),
    ("notify", "template-retire"): lambda db, args, actor: retire_template(
        db, actor=actor(args), code=args.code
    ),
    ("notify", "template-update"): lambda db, args, actor: update_template(
        db,
        actor=actor(args),
        code=args.code,
        subject=args.subject,
        body=args.body,
        channel=args.channel,
    ),
    ("notify", "summary"): lambda db, args, actor: outbox_summary(db),
    ("notify", "list"): lambda db, args, actor: list_notifications(
        db, status=args.status, customer_id=args.customer_id
    ),
    ("notify", "show"): lambda db, args, actor: get_notification(db, args.notification_id),
    ("notify", "render"): lambda db, args, actor: render_notification(
        db,
        actor=actor(args),
        notification_id=args.notification_id,
        escape_html=args.escape_html,
    ),
    ("notify", "mark-sent"): lambda db, args, actor: mark_sent(
        db, actor=actor(args), notification_id=args.notification_id
    ),
    ("notify", "cancel"): lambda db, args, actor: cancel_notification(
        db, actor=actor(args), notification_id=args.notification_id, reason=args.reason
    ),
    ("notify", "queue"): _queue,
    ("notify", "invoice-issued"): lambda db, args, actor: queue_invoice_issued(
        db, actor=actor(args), invoice_id=args.invoice_id
    ),
    ("notify", "dunning"): _reminders(run_dunning),
    ("notify", "contract-reminders"): _reminders(run_contract_reminders),
    ("notify", "policy-reminders"): _reminders(run_policy_reminders),
    ("notify", "tender-reminders"): _reminders(run_tender_reminders),
    ("notify", "ops-reminders"): _reminders(run_ops_reminders),
    ("notify", "credit-reminders"): _reminders(run_credit_reminders),
    ("notify", "hp-reminders"): _reminders(run_hp_reminders),
    ("notify", "due-reminders"): lambda db, args, actor: run_due_reminders(
        db,
        actor=actor(args),
        as_of=date_or_today(args.as_of, "as of"),
        within_days=args.within_days,
    ),
    ("notify", "preferences"): lambda db, args, actor: set_contact_preferences(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        contact_channel=args.channel,
        notifications_opt_out=args.opt_out,
    ),
}

dispatch = make_dispatch(_HANDLERS)
