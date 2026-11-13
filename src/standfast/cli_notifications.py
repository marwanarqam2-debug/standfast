"""CLI commands for notification templates and the outbox.

Nothing here sends: render fills a queued notification, mark-sent
records that a human or external tool delivered it.
"""

from __future__ import annotations

from typing import Any

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    json_object,
    reason_arg,
    text_arg,
)
from standfast.notification_access import run_portal_grant_reminders, run_telematics_reminders
from standfast.notification_audit import run_audit_reminders
from standfast.notification_commercial import (
    run_dispute_reminders,
    run_waiver_reminders,
)
from standfast.notification_experiments import (
    run_dismantle_reminders,
    run_experiment_reminders,
)
from standfast.notification_extensions import run_extension_reminders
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
from standfast.notification_handover import (
    run_handover_reminders,
    run_supplier_review_reminders,
)
from standfast.notification_operations import (
    run_approval_reminders,
    run_capacity_overcommit_reminders,
    run_capacity_reminders,
    run_checklist_reminders,
    run_corrective_action_reminders,
    run_disposal_reminders,
    run_investigation_reminders,
    run_load_check_reminders,
    run_onboarding_reminders,
    run_portal_reminders,
    run_programme_reminders,
    run_tag_reminders,
    run_weather_reminders,
)
from standfast.notification_quality import (
    run_competency_reminders,
    run_data_quality_reminders,
    run_lifecycle_reminders,
    run_yard_audit_reminders,
)
from standfast.notification_renewals import run_health_reminders, run_renewal_reminders
from standfast.notification_templates import (
    create_template,
    install_default_templates,
    list_templates,
    retire_template,
    update_template,
)
from standfast.notification_welfare import (
    run_design_check_reminders,
    run_near_miss_reminders,
    run_welfare_reminders,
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

# Every reminder generator shares one shape: an --as-of date in, an
# idempotent queue run out. One table drives both the command specs
# and the handlers, so a new reminder is one row, not two parallel
# entries that can drift apart.
_REMINDERS: tuple[tuple[str, str, Any], ...] = (
    ("dunning", "queue 7/14/30-day overdue reminders (idempotent)", run_dunning),
    (
        "contract-reminders",
        "queue 90/30/7-day contract expiry reminders (idempotent)",
        run_contract_reminders,
    ),
    (
        "ops-reminders",
        "queue stale timesheet/transfer, subcontractor insurance and cross-hire reminders",
        run_ops_reminders,
    ),
    (
        "credit-reminders",
        "queue credit-watchlist and missing-tag reminders (idempotent)",
        run_credit_reminders,
    ),
    ("hp-reminders", "queue hire-purchase arrears reminders (idempotent)", run_hp_reminders),
    ("portal-reminders", "queue due portal-pack reminders (idempotent)", run_portal_reminders),
    (
        "checklist-reminders",
        "queue stale-checklist reminders (idempotent)",
        run_checklist_reminders,
    ),
    ("tag-reminders", "queue red scaffold-tag reminders (idempotent)", run_tag_reminders),
    (
        "capacity-reminders",
        "queue capacity-overflow reminders (idempotent)",
        run_capacity_reminders,
    ),
    ("dispute-reminders", "queue dispute-ageing reminders (idempotent)", run_dispute_reminders),
    ("weather-reminders", "queue weather-risk job reminders (idempotent)", run_weather_reminders),
    (
        "overcommit-reminders",
        "queue subcontractor overcommitment reminders (idempotent)",
        run_capacity_overcommit_reminders,
    ),
    (
        "disposal-reminders",
        "queue disposal-lot closing reminders (idempotent)",
        run_disposal_reminders,
    ),
    (
        "corrective-action-reminders",
        "queue overdue corrective-action reminders (idempotent)",
        run_corrective_action_reminders,
    ),
    (
        "onboarding-reminders",
        "queue stale onboarding-case reminders (idempotent)",
        run_onboarding_reminders,
    ),
    (
        "programme-reminders",
        "queue late programme-phase reminders (idempotent)",
        run_programme_reminders,
    ),
    ("waiver-reminders", "queue exhausted-waiver reminders (idempotent)", run_waiver_reminders),
    (
        "load-check-reminders",
        "queue failed load-check reminders (idempotent)",
        run_load_check_reminders,
    ),
    (
        "investigation-reminders",
        "queue overdue investigation/recommendation reminders (idempotent)",
        run_investigation_reminders,
    ),
    (
        "approval-reminders",
        "queue expiring approval-chain reminders (idempotent)",
        run_approval_reminders,
    ),
    (
        "data-quality-reminders",
        "queue latest data-quality run reminders (idempotent)",
        run_data_quality_reminders,
    ),
    (
        "lifecycle-reminders",
        "queue replacement-due lifecycle reminders (idempotent)",
        run_lifecycle_reminders,
    ),
    (
        "competency-reminders",
        "queue competency-expiry reminders (idempotent)",
        run_competency_reminders,
    ),
    (
        "yard-audit-reminders",
        "queue overdue yard-audit action reminders (idempotent)",
        run_yard_audit_reminders,
    ),
    (
        "portal-grant-reminders",
        "queue expiring portal-grant reminders (idempotent)",
        run_portal_grant_reminders,
    ),
    (
        "telematics-reminders",
        "queue stale-telematics reminders (idempotent)",
        run_telematics_reminders,
    ),
    (
        "experiment-reminders",
        "queue due-for-conclusion experiment reminders (idempotent)",
        run_experiment_reminders,
    ),
    (
        "dismantle-reminders",
        "queue overdue dismantle-plan reminders (idempotent)",
        run_dismantle_reminders,
    ),
    (
        "extension-reminders",
        "queue pending/expired extension-request reminders (idempotent)",
        run_extension_reminders,
    ),
    (
        "audit-reminders",
        "queue segregation-finding and dormant-actor reminders (idempotent)",
        run_audit_reminders,
    ),
    (
        "policy-reminders",
        "queue 90/30/7-day policy expiry reminders (idempotent)",
        run_policy_reminders,
    ),
    (
        "renewal-reminders",
        "queue renewal cases due within thirty days (idempotent)",
        run_renewal_reminders,
    ),
    (
        "handover-reminders",
        "queue expiring handover-certificate reminders (idempotent)",
        run_handover_reminders,
    ),
    (
        "supplier-review-reminders",
        "queue long-open supplier-review reminders (idempotent)",
        run_supplier_review_reminders,
    ),
    (
        "health-reminders",
        "queue customer-health watchlist reminders (idempotent)",
        run_health_reminders,
    ),
    (
        "welfare-reminders",
        "queue open high-band welfare-check reminders (idempotent)",
        run_welfare_reminders,
    ),
    (
        "design-check-reminders",
        "queue stale independent design-check reminders (idempotent)",
        run_design_check_reminders,
    ),
    (
        "near-miss-reminders",
        "queue serious open near-miss reminders (idempotent)",
        run_near_miss_reminders,
    ),
    (
        "tender-reminders",
        "queue 14/7/1-day tender deadline reminders (idempotent)",
        run_tender_reminders,
    ),
)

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
    (
        "due-reminders",
        "queue inspection/quote/delivery reminders",
        (_AS_OF, int_arg("--within-days", default=7)),
    ),
    *((name, help_text, (_AS_OF,)) for name, help_text, _run in _REMINDERS),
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
    ("notify", "queue"): bind(
        queue_manual_notification,
        rename={"template_code": "template"},
        transforms={"variables": json_object},
    ),
    ("notify", "invoice-issued"): bind(queue_invoice_issued),
    ("notify", "due-reminders"): bind(run_due_reminders, today_dates=("as_of",)),
    **{("notify", name): bind(run, today_dates=("as_of",)) for name, _help_text, run in _REMINDERS},
    ("notify", "preferences"): bind(
        set_contact_preferences,
        rename={"contact_channel": "channel", "notifications_opt_out": "opt_out"},
    ),
}

register, register_reports, dispatch = cli_module(
    groups=(("notify", "notification templates and outbox (record only, never sends)", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
