"""Generators that queue due notifications, idempotently.

Each generator scans for work that is due and queues one
notification per (entity, stage) under a unique ``dedupe_key``, so
running a generator twice -- or on a schedule -- never duplicates.
Customers who opted out, and customers with no recorded recipient
for their preferred channel, are skipped and *counted with the
reason*, never silently dropped.

Dunning stages are 7, 14 and 30 days past the invoice due date: an
invoice 20 days overdue queues the 7- and 14-day reminders it
missed (each is a distinct stage of record), and re-running queues
nothing new. An invoice with an open or under-review dispute is
paused -- not chased for contested money -- and counted in the
result as ``paused_disputed``.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.notifications import (
    queue_notification,
    recipient_for,
)
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor


def _queue_for_customer(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    customer: Row,
    template_code: str,
    variables: dict[str, Any],
    dedupe_key: str,
    entity_type: str,
    entity_id: int,
    due_on: str | None,
    result: Row,
) -> None:
    if int(customer["notifications_opt_out"]):
        result["skipped_opt_out"] += 1
        return
    channel = str(customer["contact_channel"])
    recipient = recipient_for(customer, channel)
    if recipient is None:
        result["skipped_no_recipient"] += 1
        return
    queued = queue_notification(
        conn,
        db,
        actor=actor,
        template_code=template_code,
        customer_id=int(customer["id"]),
        recipient=recipient,
        channel=channel,
        variables=variables,
        dedupe_key=dedupe_key,
        entity_type=entity_type,
        entity_id=entity_id,
        due_on=due_on,
    )
    _tally(result, queued)


def _tally(result: Row, queued: Row | None) -> None:
    if queued is None:
        result["already_queued"] += 1
    else:
        result["queued"] += 1
        result["notification_ids"].append(int(queued["id"]))


def _queue_internal(
    conn: sqlite3.Connection,
    db: Database,
    *,
    actor: str,
    recipient: str,
    template_code: str,
    variables: dict[str, Any],
    dedupe_key: str,
    entity_type: str,
    entity_id: int | None,
    due_on: str | None,
    result: Row,
) -> None:
    """Queue one internal (company-email) reminder and tally it."""
    queued = queue_notification(
        conn,
        db,
        actor=actor,
        template_code=template_code,
        customer_id=None,
        recipient=recipient,
        channel="email",
        variables=variables,
        dedupe_key=dedupe_key,
        entity_type=entity_type,
        entity_id=entity_id,
        due_on=due_on,
    )
    _tally(result, queued)


def _customer_map(conn: sqlite3.Connection, customer_ids: set[int]) -> dict[int, Row]:
    """Customers by id in one query -- generators never fetch per row."""
    if not customer_ids:
        return {}
    placeholders = ", ".join("?" for _ in customer_ids)
    rows = fetch_all(
        conn,
        f"SELECT * FROM customers WHERE id IN ({placeholders})",  # noqa: S608 - placeholders only
        tuple(sorted(customer_ids)),
    )
    return {int(row["id"]): row for row in rows}


def _result() -> Row:
    return {
        "queued": 0,
        "already_queued": 0,
        "skipped_opt_out": 0,
        "skipped_no_recipient": 0,
        "notification_ids": [],
    }


def week_key(as_of: date) -> str:
    """ISO week label for weekly reminder dedupe keys."""
    week = as_of.isocalendar()
    return f"{week.year}-W{week.week:02d}"


def reminder_items(
    rows: Any,
    *,
    template_code: str,
    variables: tuple[str | tuple[str, Any], ...],
    dedupe_key: Callable[[Row], str],
    entity_type: str | Callable[[Row], str],
    entity_id: str | Callable[[Row], int | None] | None = "id",
    due_on: str | Callable[[Row], str | None],
    customer_id: str | None = None,
) -> list[Row]:
    """Declare reminder items from scanned rows, without dict boilerplate.

    Each generator used to hand-build the same item dict per row:
    template, variables copied (or renamed/computed) from the row,
    dedupe key, entity, due date. Here ``variables`` names row
    keys directly, or ``(name, row_key)`` renames and
    ``(name, callable)`` computations; ``entity_id``/``due_on``
    are row keys or callables. The item shape the runners consume
    is unchanged.
    """
    items: list[Row] = []
    for row in rows:
        values: dict[str, Any] = {}
        for variable in variables:
            if isinstance(variable, str):
                values[variable] = row[variable]
            else:
                name, source = variable
                values[name] = source(row) if callable(source) else row[source]
        item: Row = {
            "template_code": template_code,
            "variables": values,
            "dedupe_key": dedupe_key(row),
            "entity_type": entity_type(row) if callable(entity_type) else entity_type,
            "entity_id": (
                None
                if entity_id is None
                else entity_id(row)
                if callable(entity_id)
                else int(row[entity_id])
            ),
            "due_on": due_on(row) if callable(due_on) else row[due_on],
        }
        if customer_id is not None:
            item["customer_id"] = int(row[customer_id])
        items.append(item)
    return items


def run_internal_reminders(
    db: Database,
    *,
    actor: str,
    as_of: date,
    items: list[Row],
    skipped_count: int | None = None,
) -> Row:
    """Queue internal reminders to the company email, idempotently.

    Every internal generator used to repeat the same prologue --
    profile, recipient, result shape, skipped-without-recipient
    counting, one transaction -- around its own scan. The scan
    stays with the generator; this runner owns the prologue.
    Each item carries template_code, variables (company_name is
    added here), dedupe_key, entity_type, entity_id and due_on.
    Without a company email every item counts as skipped, never
    queued to nowhere -- unless the generator passes
    ``skipped_count``: staged expiry reminders count due records,
    not the stage items they expand into.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    if recipient is None:
        result["skipped_no_recipient"] += len(items) if skipped_count is None else skipped_count
        return result
    with db.transaction() as conn:
        for item in items:
            _queue_internal(
                conn,
                db,
                actor=actor,
                recipient=recipient,
                template_code=str(item["template_code"]),
                variables={**item["variables"], "company_name": company},
                dedupe_key=str(item["dedupe_key"]),
                entity_type=str(item["entity_type"]),
                entity_id=item["entity_id"],
                due_on=item["due_on"],
                result=result,
            )
    return result


def queue_internal(
    db: Database,
    *,
    actor: str,
    as_of: date,
    rows: Any,
    template_code: str,
    variables: tuple[str | tuple[str, Any], ...],
    dedupe_key: Callable[[Row], str],
    entity_type: str | Callable[[Row], str],
    entity_id: str | Callable[[Row], int | None] | None = "id",
    due_on: str | Callable[[Row], str | None] | None = None,
) -> Row:
    """Declare and queue one internal reminder set in one call.

    Most generators scan rows, declare items, then hand them to
    the internal runner -- three statements restating the same
    actor/as_of pair. This is that shape stated once; ``due_on``
    defaults to the run date, the common case the generators
    used to spell as a lambda ignoring its row. Multi-set
    generators use :func:`queue_internal_sets`.
    """
    return run_internal_reminders(
        db,
        actor=actor,
        as_of=as_of,
        items=reminder_items(
            rows,
            template_code=template_code,
            variables=variables,
            dedupe_key=dedupe_key,
            entity_type=entity_type,
            entity_id=entity_id,
            due_on=due_on if due_on is not None else lambda row: as_of.isoformat(),
        ),
    )


def queue_internal_sets(
    db: Database,
    *,
    actor: str,
    as_of: date,
    sets: tuple[dict[str, Any], ...],
) -> Row:
    """Declare and queue several internal reminder sets in one call.

    Multi-set generators (pending + expired, findings + dormant
    actors) used to build an items list set by set and hand it to
    the runner; each set here is the ``reminder_items`` declaration
    as a dict, with ``due_on`` defaulting to the run date exactly
    as in :func:`queue_internal`. One runner call, one transaction,
    one result tally across every set.
    """
    items: list[Row] = []
    for spec in sets:
        spec = dict(spec)
        if spec.get("due_on") is None:
            spec["due_on"] = lambda row: as_of.isoformat()
        items += reminder_items(**spec)
    return run_internal_reminders(db, actor=actor, as_of=as_of, items=items)


def run_customer_reminders(
    db: Database,
    *,
    actor: str,
    as_of: date,
    items: list[Row],
    extra: Row | None = None,
) -> Row:
    """Queue customer reminders from declared items, idempotently.

    Each item carries customer_id plus the same fields as an
    internal item; company_name and customer_name are added here.
    Customers are fetched in one query. An item whose customer
    row is missing counts as skipped_no_recipient (the
    hire-purchase generator relies on this); opt-outs and
    missing recipients are counted by _queue_for_customer.
    """
    actor = require_actor(actor)
    company = str(company_profile(db)["name"])
    result = _result()
    result["as_of"] = as_of.isoformat()
    if extra:
        result.update(extra)
    with db.transaction() as conn:
        customers = _customer_map(conn, {int(item["customer_id"]) for item in items})
        for item in items:
            customer = customers.get(int(item["customer_id"]))
            if customer is None:
                result["skipped_no_recipient"] += 1
                continue
            _queue_for_customer(
                conn,
                db,
                actor=actor,
                customer=customer,
                template_code=str(item["template_code"]),
                variables={
                    **item["variables"],
                    "company_name": company,
                    "customer_name": customer["name"],
                },
                dedupe_key=str(item["dedupe_key"]),
                entity_type=str(item["entity_type"]),
                entity_id=int(item["entity_id"]),
                due_on=item["due_on"],
                result=result,
            )
    return result


def queue_customer(
    db: Database,
    *,
    actor: str,
    as_of: date,
    rows: Any,
    template_code: str,
    variables: tuple[str | tuple[str, Any], ...],
    dedupe_key: Callable[[Row], str],
    entity_type: str | Callable[[Row], str],
    entity_id: str | Callable[[Row], int | None] | None = "id",
    due_on: str | Callable[[Row], str | None] | None = None,
    customer_id: str = "customer_id",
) -> Row:
    """Declare and queue one customer reminder set in one call.

    The customer-facing twin of :func:`queue_internal`: same
    declaration shape, ``due_on`` defaulting to the run date,
    opt-outs and missing recipients counted by the runner.
    """
    return run_customer_reminders(
        db,
        actor=actor,
        as_of=as_of,
        items=reminder_items(
            rows,
            template_code=template_code,
            variables=variables,
            dedupe_key=dedupe_key,
            entity_type=entity_type,
            entity_id=entity_id,
            due_on=due_on if due_on is not None else lambda row: as_of.isoformat(),
            customer_id=customer_id,
        ),
    )


# Expiry generators live in notification_expiry; re-exported here so
# existing imports keep working.
from standfast.notification_credit import run_credit_reminders  # noqa: E402
from standfast.notification_due import (  # noqa: E402
    DUNNING_STAGES_DAYS,
    queue_invoice_issued,
    run_due_reminders,
    run_dunning,
)
from standfast.notification_expiry import (  # noqa: E402
    run_contract_reminders,
    run_policy_reminders,
    run_tender_reminders,
)
from standfast.notification_hp import run_hp_reminders  # noqa: E402
from standfast.notification_ops import run_ops_reminders  # noqa: E402

__all__ = [
    "DUNNING_STAGES_DAYS",
    "queue_invoice_issued",
    "run_contract_reminders",
    "run_credit_reminders",
    "run_due_reminders",
    "run_dunning",
    "run_hp_reminders",
    "run_ops_reminders",
    "run_policy_reminders",
    "run_tender_reminders",
]
