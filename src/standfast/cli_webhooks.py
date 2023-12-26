"""CLI commands for webhook subscriptions and the outbox."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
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
            ("--name", {"required": True}),
            ("--url", {"required": True}),
            _EVENT_ARG,
            (
                "--secret-ref",
                {
                    "required": True,
                    "help": "environment variable holding the signing secret",
                },
            ),
            ("--max-attempts", {"type": int, "default": 5}),
        ),
    ),
    ("subscriptions", "list subscriptions with queued/dead counts", (("--status", {}),)),
    ("subscription", "show one subscription", (("subscription_id", {"type": int}),)),
    (
        "update",
        "change a subscription's URL, events, secret ref or attempts",
        (
            ("subscription_id", {"type": int}),
            ("--url", {}),
            _EVENT_ARG,
            ("--secret-ref", {}),
            ("--max-attempts", {"type": int}),
        ),
    ),
    (
        "pause",
        "pause a subscription (events missed, not replayed)",
        (("subscription_id", {"type": int}),),
    ),
    ("resume", "resume a paused subscription", (("subscription_id", {"type": int}),)),
    ("sync", "queue events from the audit trail", ()),
    ("test", "queue a webhook.test event", (("subscription_id", {"type": int}),)),
    (
        "dispatch",
        "attempt delivery of due queued events (the only sender)",
        (("--limit", {"type": int, "default": 50}),),
    ),
    (
        "events",
        "list outbox events, newest first",
        (
            ("--status", {}),
            ("--subscription-id", {"type": int}),
            ("--limit", {"type": int, "default": 100}),
        ),
    ),
    ("event", "show one event with attempt history", (("event_id", {"type": int}),)),
    ("retry", "requeue a dead-lettered event", (("event_id", {"type": int}),)),
    (
        "cancel",
        "cancel a queued or dead event",
        (("event_id", {"type": int}), ("--reason", {"required": True})),
    ),
)


_REPORTS: tuple[CommandSpec, ...] = (
    (
        "webhook-delivery",
        "webhook outbox health and dead letters",
        (("--as-of", {"help": "ISO date (default: today)"}),),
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
    ("webhook", "subscriptions"): lambda db, args, actor: list_subscriptions(
        db, status=args.status
    ),
    ("webhook", "subscription"): lambda db, args, actor: get_subscription(db, args.subscription_id),
    ("webhook", "update"): _update,
    ("webhook", "pause"): lambda db, args, actor: set_subscription_status(
        db, actor=actor(args), subscription_id=args.subscription_id, status="paused"
    ),
    ("webhook", "resume"): lambda db, args, actor: set_subscription_status(
        db, actor=actor(args), subscription_id=args.subscription_id, status="active"
    ),
    ("webhook", "sync"): lambda db, args, actor: sync_webhooks(db, actor=actor(args)),
    ("webhook", "test"): lambda db, args, actor: queue_test_event(
        db, actor=actor(args), subscription_id=args.subscription_id
    ),
    ("webhook", "dispatch"): lambda db, args, actor: dispatch_webhooks(
        db, actor=actor(args), limit=args.limit
    ),
    ("webhook", "events"): lambda db, args, actor: list_events(
        db, status=args.status, subscription_id=args.subscription_id, limit=args.limit
    ),
    ("webhook", "event"): lambda db, args, actor: get_event(db, args.event_id),
    ("webhook", "retry"): lambda db, args, actor: retry_event(
        db, actor=actor(args), event_id=args.event_id
    ),
    ("webhook", "cancel"): lambda db, args, actor: cancel_event(
        db, actor=actor(args), event_id=args.event_id, reason=args.reason
    ),
    ("report", "webhook-delivery"): lambda db, args, actor: delivery_report(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
}

dispatch = make_dispatch(_HANDLERS)
