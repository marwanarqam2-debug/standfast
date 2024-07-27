# Webhooks

Webhooks tell other systems that something happened: a hire was
reserved, an invoice issued, a delivery completed. They are an
outbox, not a side effect. Domain mutations write audit rows as
always; `webhook sync` turns new audit rows into queued events for
each active subscription, and `webhook dispatch` -- and only
dispatch -- delivers them. Nothing is sent by any other command,
and dispatch with no due events sends nothing.

```bash
standfast --actor sam webhook subscribe --name ops \
    --url https://example.invalid/hooks/standfast \
    --event hire.reserved --event invoice.issued \
    --secret-ref STANDFAST_WEBHOOK_OPS_SECRET
standfast --actor sam webhook sync
STANDFAST_WEBHOOK_OPS_SECRET=... standfast --actor sam webhook dispatch
standfast webhook events --status dead
standfast report webhook-delivery
```

## Subscriptions

A subscription has a name, an `http(s)` URL (no embedded
credentials, no fragment), a closed list of event types, and a
secret *reference*: the name of an environment variable, never the
secret itself. The secret value is read from the environment at
dispatch time only, so it never lands in the database, an export,
or a log. Event types are `hire.created`, `hire.reserved`,
`hire.dispatched`, `hire.closed`, `hire.cancelled`,
`quote.created`, `quote.accepted`, `quote.converted`,
`invoice.issued`, `invoice.payment_recorded`,
`delivery.completed`, `job.completed`, `certification.granted`,
`intake.accepted`, `component_test.recorded`,
`vehicle_inspection.recorded`, `service_request.created` and
`service_request.converted`. `webhook test ID` queues a synthetic
`webhook.test` event to prove a receiver works.

A new subscription starts at the audit head: history is not
replayed. Pausing a subscription stops sync for it, and resuming
jumps its watermark to the head -- events missed while paused are
missed, deliberately, rather than delivered stale. Sync is
exactly-once per subscription per audit row, enforced by a unique
index, so running it twice queues nothing twice.

## Delivery

Dispatch sends each due event as a JSON POST:

```json
{"event": "hire.reserved", "occurred_at": "...", "actor": "sam",
 "entity": {"type": "hire", "id": 12}, "detail": {...}}
```

Headers: `X-Standfast-Event` (the event type),
`X-Standfast-Delivery` (the event id -- delivery is at-least-once,
so receivers dedupe on this), and `X-Standfast-Signature:
t=<unix>,v1=<hex>`, an HMAC-SHA256 over `"<t>.<body>"` keyed with
the subscription secret. Receivers should verify the signature
and reject timestamps more than a few minutes old; the
`verify_signature` helper in `standfast.webhook_dispatch` shows
the exact construction.

A 2xx response delivers. Anything else -- another status, a
timeout, a connection failure -- records an attempt with the
status or error and a bounded response excerpt, and reschedules
with exponential backoff: 60 seconds doubling, capped at one
hour. After the subscription's `max_attempts` (default from the
`webhooks.default_max_attempts` setting) the event dead-letters.
Dead letters are visible in `webhook events --status dead`, the
`report webhook-delivery` report, metrics, KPIs, and an ops
reminder; `webhook retry ID` requeues one with a fresh attempt
budget (attempt numbering continues from history), and
`webhook cancel ID --reason TEXT` retires a queued or dead event.

If a due event's secret variable is not set, dispatch refuses the
whole run before sending anything and burns no attempts -- a
misconfigured environment must not dead-letter real events.

The network call happens outside any database transaction, and
the outcome is recorded per event only if it is still queued, so
cancelling an event while dispatch is in flight wins.
