"""CLI commands for notification templates and the outbox.

Nothing here sends: render fills a queued notification, mark-sent
records that a human or external tool delivered it.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from standfast.cli_args import Handler, date_or_today, make_dispatch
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


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    notify = sub.add_parser(
        "notify", help="notification templates and outbox (record only, never sends)"
    ).add_subparsers(dest="subcommand", required=True)

    notify.add_parser("install-defaults", help="install standard templates (idempotent)")
    templates = notify.add_parser("templates", help="list templates")
    templates.add_argument("--status", choices=["active", "retired"])
    create = notify.add_parser("template-create", help="create a template")
    create.add_argument("--code", required=True)
    create.add_argument("--channel", choices=["email", "sms", "letter"], default="email")
    create.add_argument("--subject", default="")
    create.add_argument("--body", required=True, help="text with {variable} placeholders")
    update = notify.add_parser("template-update", help="edit an active template")
    update.add_argument("code")
    update.add_argument("--channel", choices=["email", "sms", "letter"])
    update.add_argument("--subject")
    update.add_argument("--body")
    retire = notify.add_parser("template-retire", help="retire a template")
    retire.add_argument("code")

    notify.add_parser("summary", help="outbox counts by status and channel")
    listing = notify.add_parser("list", help="list outbox notifications")
    listing.add_argument("--status", choices=["queued", "rendered", "sent", "cancelled"])
    listing.add_argument("--customer-id", type=int)
    show = notify.add_parser("show", help="show one notification")
    show.add_argument("notification_id", type=int)
    render = notify.add_parser("render", help="fill a queued notification from its template")
    render.add_argument("notification_id", type=int)
    render.add_argument("--escape-html", action="store_true")
    sent = notify.add_parser("mark-sent", help="record delivery by a human or external tool")
    sent.add_argument("notification_id", type=int)
    cancel = notify.add_parser("cancel", help="cancel a queued/rendered notification")
    cancel.add_argument("notification_id", type=int)
    cancel.add_argument("--reason", required=True)

    queue = notify.add_parser("queue", help="queue one notification by hand")
    queue.add_argument("--template", required=True)
    queue.add_argument("--customer-id", type=int, required=True)
    queue.add_argument("--variables", required=True, help="JSON object of template variables")
    issued = notify.add_parser("invoice-issued", help="queue the issued-invoice message")
    issued.add_argument("invoice_id", type=int)
    dunning = notify.add_parser("dunning", help="queue 7/14/30-day overdue reminders (idempotent)")
    dunning.add_argument("--as-of", help="ISO date, default today")
    due = notify.add_parser("due-reminders", help="queue inspection/quote/delivery reminders")
    contract_reminders = notify.add_parser(
        "contract-reminders", help="queue 90/30/7-day contract expiry reminders (idempotent)"
    )
    contract_reminders.add_argument("--as-of", help="ISO date, default today")
    ops = notify.add_parser(
        "ops-reminders",
        help="queue stale timesheet/transfer, subcontractor insurance and cross-hire reminders",
    )
    ops.add_argument("--as-of", help="ISO date, default today")
    credit_reminders = notify.add_parser(
        "credit-reminders",
        help="queue credit-watchlist and missing-tag reminders (idempotent)",
    )
    credit_reminders.add_argument("--as-of", help="ISO date, default today")
    hp_reminders = notify.add_parser(
        "hp-reminders", help="queue hire-purchase arrears reminders (idempotent)"
    )
    hp_reminders.add_argument("--as-of", help="ISO date, default today")
    policy_reminders = notify.add_parser(
        "policy-reminders", help="queue 90/30/7-day policy expiry reminders (idempotent)"
    )
    policy_reminders.add_argument("--as-of", help="ISO date, default today")
    tender_reminders = notify.add_parser(
        "tender-reminders", help="queue 14/7/1-day tender deadline reminders (idempotent)"
    )
    tender_reminders.add_argument("--as-of", help="ISO date, default today")
    due.add_argument("--as-of", help="ISO date, default today")
    due.add_argument("--within-days", type=int, default=7)

    prefs = notify.add_parser("preferences", help="customer contact preferences")
    prefs.add_argument("customer_id", type=int)
    prefs.add_argument("--channel", choices=["email", "sms", "letter"])
    prefs.add_argument("--opt-out", action="store_true", default=None)
    prefs.add_argument("--opt-in", dest="opt_out", action="store_false")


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
