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
    bind,
    date_or_today,
    id_arg,
    int_arg,
    make_dispatch,
    reason_arg,
    text_arg,
)
from standfast.errors import ValidationError
from standfast.notification_audit import run_audit_reminders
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
from standfast.notification_round25 import run_checklist_reminders, run_portal_reminders
from standfast.notification_round26 import (
    run_capacity_reminders,
    run_dispute_reminders,
    run_tag_reminders,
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
_NOTIFICATION_ID = id_arg("notification_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    ("install-defaults", "install standard templates (idempotent)", ()),
    ("templates", "list templates", (("--status", {"choices": ["active", "retired"]}),)),
    (
        "template-create",
        "create a template",
        (
            text_arg("--code", required=True),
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
            int_arg("--customer-id"),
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
        (_NOTIFICATION_ID, reason_arg()),
    ),
    (
        "queue",
        "queue one notification by hand",
        (
            text_arg("--template", required=True),
            int_arg("--customer-id", required=True),
            ("--variables", {"required": True, "help": "JSON object of template variables"}),
        ),
    ),
    ("invoice-issued", "queue the issued-invoice message", (id_arg("invoice_id"),)),
    ("dunning", "queue 7/14/30-day overdue reminders (idempotent)", (_AS_OF,)),
    (
        "due-reminders",
        "queue inspection/quote/delivery reminders",
        (_AS_OF, int_arg("--within-days", default=7)),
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
    ("portal-reminders", "queue due portal-pack reminders (idempotent)", (_AS_OF,)),
    ("checklist-reminders", "queue stale-checklist reminders (idempotent)", (_AS_OF,)),
    ("tag-reminders", "queue red scaffold-tag reminders (idempotent)", (_AS_OF,)),
    ("capacity-reminders", "queue capacity-overflow reminders (idempotent)", (_AS_OF,)),
    ("dispute-reminders", "queue dispute-ageing reminders (idempotent)", (_AS_OF,)),
    (
        "audit-reminders",
        "queue segregation-finding and dormant-actor reminders (idempotent)",
        (_AS_OF,),
    ),
    ("policy-reminders", "queue 90/30/7-day policy expiry reminders (idempotent)", (_AS_OF,)),
    ("tender-reminders", "queue 14/7/1-day tender deadline reminders (idempotent)", (_AS_OF,)),
    (
        "preferences",
        "customer contact preferences",
        (
            id_arg("customer_id"),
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
    ("notify", "install-defaults"): bind(install_default_templates),
    ("notify", "templates"): bind(list_templates),
    ("notify", "template-create"): bind(create_template),
    ("notify", "template-retire"): bind(retire_template),
    ("notify", "template-update"): bind(update_template),
    ("notify", "summary"): bind(outbox_summary),
    ("notify", "list"): bind(list_notifications),
    ("notify", "show"): bind(get_notification),
    ("notify", "render"): bind(render_notification),
    ("notify", "mark-sent"): bind(mark_sent),
    ("notify", "cancel"): bind(cancel_notification),
    ("notify", "queue"): _queue,
    ("notify", "invoice-issued"): bind(queue_invoice_issued),
    ("notify", "dunning"): _reminders(run_dunning),
    ("notify", "contract-reminders"): _reminders(run_contract_reminders),
    ("notify", "policy-reminders"): _reminders(run_policy_reminders),
    ("notify", "tender-reminders"): _reminders(run_tender_reminders),
    ("notify", "ops-reminders"): _reminders(run_ops_reminders),
    ("notify", "credit-reminders"): _reminders(run_credit_reminders),
    ("notify", "audit-reminders"): _reminders(run_audit_reminders),
    ("notify", "portal-reminders"): _reminders(run_portal_reminders),
    ("notify", "checklist-reminders"): _reminders(run_checklist_reminders),
    ("notify", "tag-reminders"): _reminders(run_tag_reminders),
    ("notify", "capacity-reminders"): _reminders(run_capacity_reminders),
    ("notify", "dispute-reminders"): _reminders(run_dispute_reminders),
    ("notify", "hp-reminders"): _reminders(run_hp_reminders),
    ("notify", "due-reminders"): bind(run_due_reminders, today_dates=("as_of",)),
    ("notify", "preferences"): bind(
        set_contact_preferences,
        rename={"contact_channel": "channel", "notifications_opt_out": "opt_out"},
    ),
}

dispatch = make_dispatch(_HANDLERS)
