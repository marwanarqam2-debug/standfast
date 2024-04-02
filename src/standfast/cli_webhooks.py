"""CLI commands for webhook subscriptions and the outbox."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    as_of_arg,
    bind,
    id_arg,
    int_arg,
    make_dispatch,
    reason_arg,
    text_arg,
)
from standfast.store import Database
from standfast.webhook_dispatch import cancel_event, dispatch_webhooks, retry_event
from standfast.webhook_reports import delivery_report
from standfast.webhook_sync import get_event, list_events, queue_test_event, sync_webhooks
from standfast.webhooks import (
    SUBSCRIBABLE_EVENT_TYPES,
    create_subscription,
    get_subscription,
    list_subscriptions,
    set_subscription_status,
    update_subscription,
)

_EVENT_ARG = (
    "--event",
    {
        "action": "append",
        "dest": "event_types",
        "metavar": "TYPE",
        "help": "event type (repeatable): " + ", ".join(SUBSCRIBABLE_EVENT_TYPES),
    },
)

_COMMANDS: tuple[CommandSpec, ...] = (
    ("event-types", "list subscribable event types", ()),
    (
        "subscribe",
        "subscribe a receiver URL to event types",
        (
            text_arg("--name", required=True),
            text_arg("--url", required=True),
            _EVENT_ARG,
            (
                "--secret-ref",
                {
                    "required": True,
                    "help": "environment variable holding the signing secret",
                },
            ),
            int_arg("--max-attempts"),
        ),
    ),
    ("subscriptions", "list subscriptions with queued/dead counts", (("--status", {}),)),
    ("subscription", "show one subscription", (id_arg("subscription_id"),)),
    (
        "update",
        "change a subscription's URL, events, secret ref or attempts",
        (
            id_arg("subscription_id"),
            ("--url", {}),
            _EVENT_ARG,
            ("--secret-ref", {}),
            int_arg("--max-attempts"),
        ),
    ),
    (
        "pause",
        "pause a subscription (events missed, not replayed)",
        (id_arg("subscription_id"),),
    ),
    ("resume", "resume a paused subscription", (id_arg("subscription_id"),)),
    ("sync", "queue events from the audit trail", ()),
    ("test", "queue a webhook.test event", (id_arg("subscription_id"),)),
    (
        "dispatch",
        "attempt delivery of due queued events (the only sender)",
        (int_arg("--limit", default=50),),
    ),
    (
        "events",
        "list outbox events, newest first",
        (
            ("--status", {}),
            int_arg("--subscription-id"),
            int_arg("--limit", default=100),
        ),
    ),
    ("event", "show one event with attempt history", (id_arg("event_id"),)),
    ("retry", "requeue a dead-lettered event", (id_arg("event_id"),)),
    (
        "cancel",
        "cancel a queued or dead event",
        (id_arg("event_id"), reason_arg()),
    ),
)


_REPORTS: tuple[CommandSpec, ...] = (
    (
        "webhook-delivery",
        "webhook outbox health and dead letters",
        (as_of_arg(),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "webhook", "webhook subscriptions and delivery outbox", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


def _subscribe(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> object:
    return create_subscription(
        db,
        actor=actor(args),
        name=args.name,
        url=args.url,
        event_types=args.event_types or [],
        secret_ref=args.secret_ref,
        max_attempts=args.max_attempts,
    )


def _update(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> object:
    return update_subscription(
        db,
        actor=actor(args),
        subscription_id=args.subscription_id,
        url=args.url,
        event_types=args.event_types,
        secret_ref=args.secret_ref,
        max_attempts=args.max_attempts,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("webhook", "event-types"): lambda db, args, actor: [
        {"event_type": event_type} for event_type in SUBSCRIBABLE_EVENT_TYPES
    ],
    ("webhook", "subscribe"): _subscribe,
    ("webhook", "subscriptions"): bind(list_subscriptions),
    ("webhook", "subscription"): bind(get_subscription),
    ("webhook", "update"): _update,
    ("webhook", "pause"): bind(set_subscription_status, consts={"status": "paused"}),
    ("webhook", "resume"): bind(set_subscription_status, consts={"status": "active"}),
    ("webhook", "sync"): bind(sync_webhooks),
    ("webhook", "test"): bind(queue_test_event),
    ("webhook", "dispatch"): bind(dispatch_webhooks),
    ("webhook", "events"): bind(list_events),
    ("webhook", "event"): bind(get_event),
    ("webhook", "retry"): bind(retry_event),
    ("webhook", "cancel"): bind(cancel_event),
    ("report", "webhook-delivery"): bind(delivery_report, dates=("as_of",)),
}

dispatch = make_dispatch(_HANDLERS)
