"""CLI commands for notification templates and the outbox.

Nothing here sends: render fills a queued notification, mark-sent
records that a human or external tool delivered it.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.cli_args import date_or_today
from standfast.notification_generators import (
    queue_invoice_issued,
    run_due_reminders,
    run_dunning,
)
from standfast.notifications import (
    cancel_notification,
    create_template,
    get_notification,
    install_default_templates,
    list_notifications,
    list_templates,
    mark_sent,
    render_notification,
    retire_template,
    set_contact_preferences,
)
from standfast.store import Database

NOT_HANDLED = object()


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
    retire = notify.add_parser("template-retire", help="retire a template")
    retire.add_argument("code")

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

    issued = notify.add_parser("invoice-issued", help="queue the issued-invoice message")
    issued.add_argument("invoice_id", type=int)
    dunning = notify.add_parser("dunning", help="queue 7/14/30-day overdue reminders (idempotent)")
    dunning.add_argument("--as-of", help="ISO date, default today")
    due = notify.add_parser("due-reminders", help="queue inspection/quote/delivery reminders")
    due.add_argument("--as-of", help="ISO date, default today")
    due.add_argument("--within-days", type=int, default=7)

    prefs = notify.add_parser("preferences", help="customer contact preferences")
    prefs.add_argument("customer_id", type=int)
    prefs.add_argument("--channel", choices=["email", "sms", "letter"])
    prefs.add_argument("--opt-out", action="store_true", default=None)
    prefs.add_argument("--opt-in", dest="opt_out", action="store_false")


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    if args.command != "notify":
        return NOT_HANDLED
    if args.subcommand == "install-defaults":
        return install_default_templates(db, actor=actor(args))
    if args.subcommand == "templates":
        return list_templates(db, status=args.status)
    if args.subcommand == "template-create":
        return create_template(
            db,
            actor=actor(args),
            code=args.code,
            channel=args.channel,
            subject=args.subject,
            body=args.body,
        )
    if args.subcommand == "template-retire":
        return retire_template(db, actor=actor(args), code=args.code)
    if args.subcommand == "list":
        return list_notifications(db, status=args.status, customer_id=args.customer_id)
    if args.subcommand == "show":
        return get_notification(db, args.notification_id)
    if args.subcommand == "render":
        return render_notification(
            db,
            actor=actor(args),
            notification_id=args.notification_id,
            escape_html=args.escape_html,
        )
    if args.subcommand == "mark-sent":
        return mark_sent(db, actor=actor(args), notification_id=args.notification_id)
    if args.subcommand == "cancel":
        return cancel_notification(
            db, actor=actor(args), notification_id=args.notification_id, reason=args.reason
        )
    if args.subcommand == "invoice-issued":
        return queue_invoice_issued(db, actor=actor(args), invoice_id=args.invoice_id)
    if args.subcommand == "dunning":
        return run_dunning(db, actor=actor(args), as_of=date_or_today(args.as_of, "as of"))
    if args.subcommand == "due-reminders":
        return run_due_reminders(
            db,
            actor=actor(args),
            as_of=date_or_today(args.as_of, "as of"),
            within_days=args.within_days,
        )
    if args.subcommand == "preferences":
        return set_contact_preferences(
            db,
            actor=actor(args),
            customer_id=args.customer_id,
            contact_channel=args.channel,
            notifications_opt_out=args.opt_out,
        )
    return NOT_HANDLED
