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
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from standfast.disputes import open_dispute_invoice_ids
from standfast.errors import NotFoundError, StateError
from standfast.money import format_money
from standfast.notifications import (
    queue_notification,
    recipient_for,
)
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all, fetch_one, fetch_required
from standfast.validate import require_actor, require_non_negative_int

DUNNING_STAGES_DAYS = (7, 14, 30)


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


def queue_invoice_issued(db: Database, *, actor: str, invoice_id: int) -> Row:
    """Queue the issued-invoice message for one issued invoice."""
    actor = require_actor(actor)
    company = str(company_profile(db)["name"])
    result = _result()
    with db.transaction() as conn:
        invoice = fetch_one(
            conn,
            "SELECT i.*, c.name AS customer_name FROM invoices i"
            " JOIN customers c ON c.id = i.customer_id WHERE i.id = ?",
            (invoice_id,),
        )
        if invoice is None:
            raise NotFoundError(f"invoice {invoice_id} does not exist", code="invoice_not_found")
        if invoice["status"] != "issued":
            raise StateError(
                f"invoice {invoice['reference']} is {invoice['status']}; "
                "only issued invoices notify",
                code="invoice_not_issued",
            )
        customer = fetch_required(
            conn, "SELECT * FROM customers WHERE id = ?", (invoice["customer_id"],)
        )
        _queue_for_customer(
            conn,
            db,
            actor=actor,
            customer=customer,
            template_code="invoice_issued",
            variables={
                "invoice_reference": invoice["reference"],
                "company_name": company,
                "customer_name": customer["name"],
                "total": format_money(int(invoice["total_cents"])),
                "due_on": invoice["due_on"],
            },
            dedupe_key=f"invoice:{invoice_id}:issued",
            entity_type="invoice",
            entity_id=invoice_id,
            due_on=str(invoice["due_on"]),
            result=result,
        )
    return result


def run_dunning(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue overdue reminders at the 7/14/30-day stages."""
    with db.read() as conn:
        disputed = open_dispute_invoice_ids(conn)
        invoices = fetch_all(
            conn,
            "SELECT i.*, c.name AS customer_name,"
            " i.total_cents"
            " - COALESCE((SELECT SUM(p.amount_cents) FROM payments p"
            "             WHERE p.invoice_id = i.id), 0)"
            " - COALESCE((SELECT SUM(cn.amount_cents) FROM credit_notes cn"
            "             WHERE cn.invoice_id = i.id), 0) AS balance_cents"
            " FROM invoices i JOIN customers c ON c.id = i.customer_id"
            " WHERE i.status = 'issued' AND i.due_on < ? ORDER BY i.due_on, i.id",
            (as_of.isoformat(),),
        )
    items: list[Row] = []
    paused_disputed = 0
    for invoice in invoices:
        balance = int(invoice["balance_cents"])
        if balance <= 0:
            continue
        if int(invoice["id"]) in disputed:
            paused_disputed += 1
            continue
        days_overdue = (as_of - date.fromisoformat(str(invoice["due_on"]))).days
        for stage in DUNNING_STAGES_DAYS:
            if days_overdue < stage:
                continue
            items.append(
                {
                    "customer_id": int(invoice["customer_id"]),
                    "template_code": "invoice_overdue",
                    "variables": {
                        "invoice_reference": invoice["reference"],
                        "due_on": invoice["due_on"],
                        "balance": format_money(balance),
                    },
                    "dedupe_key": f"invoice:{invoice['id']}:overdue:{stage}",
                    "entity_type": "invoice",
                    "entity_id": int(invoice["id"]),
                    "due_on": str(invoice["due_on"]),
                }
            )
    return run_customer_reminders(
        db,
        actor=actor,
        as_of=as_of,
        items=items,
        extra={"stages_days": list(DUNNING_STAGES_DAYS), "paused_disputed": paused_disputed},
    )


@dataclass(frozen=True)
class _DueSpec:
    """One customer-facing due reminder: query, template, dedupe."""

    template_code: str
    entity_type: str
    id_field: str
    query: str
    params: Callable[[date, str], tuple[Any, ...]]
    variables: Callable[[Row], dict[str, Any]]
    dedupe_key: Callable[[Row], str]
    due_field: str


_DUE_SPECS: tuple[_DueSpec, ...] = (
    _DueSpec(
        "inspection_due",
        "hire",
        "hire_id",
        "SELECT h.id AS hire_id, h.reference, h.customer_id,"
        " COALESCE(latest.next_due_date, h.start_date) AS next_due_date"
        " FROM hires h"
        " LEFT JOIN (SELECT hire_id, MAX(next_due_date) AS next_due_date"
        "            FROM inspections GROUP BY hire_id) latest"
        "   ON latest.hire_id = h.id"
        " WHERE h.status = 'on_hire'"
        " AND COALESCE(latest.next_due_date, h.start_date) <= ?"
        " ORDER BY next_due_date, h.id",
        lambda as_of, horizon: (horizon,),
        lambda row: {"hire_reference": row["reference"], "next_due_date": row["next_due_date"]},
        lambda row: f"hire:{row['hire_id']}:inspection:{row['next_due_date']}",
        "next_due_date",
    ),
    _DueSpec(
        "quote_expiring",
        "quote",
        "id",
        "SELECT * FROM quotes WHERE status = 'sent'"
        " AND valid_until >= ? AND valid_until <= ? ORDER BY valid_until, id",
        lambda as_of, horizon: (as_of.isoformat(), horizon),
        lambda row: {"quote_reference": row["reference"], "valid_until": row["valid_until"]},
        lambda row: f"quote:{row['id']}:expiring:{row['valid_until']}",
        "valid_until",
    ),
    _DueSpec(
        "delivery_scheduled",
        "delivery",
        "id",
        "SELECT d.*, h.customer_id FROM deliveries d"
        " JOIN hires h ON h.id = d.hire_id"
        " WHERE d.status = 'planned' AND d.scheduled_date >= ?"
        " AND d.scheduled_date <= ? ORDER BY d.scheduled_date, d.id",
        lambda as_of, horizon: (as_of.isoformat(), horizon),
        lambda row: {
            "kind": row["kind"],
            "delivery_reference": row["reference"],
            "scheduled_date": row["scheduled_date"],
            "window_start": row["window_start"],
            "window_end": row["window_end"],
        },
        lambda row: f"delivery:{row['id']}:scheduled:{row['scheduled_date']}",
        "scheduled_date",
    ),
)


def run_due_reminders(db: Database, *, actor: str, as_of: date, within_days: int = 7) -> Row:
    """Queue inspection-due, quote-expiring and delivery reminders."""
    require_non_negative_int(within_days, field="within days")
    horizon = (as_of + timedelta(days=within_days)).isoformat()
    items: list[Row] = []
    with db.read() as conn:
        for spec in _DUE_SPECS:
            for row in fetch_all(conn, spec.query, spec.params(as_of, horizon)):
                items.append(
                    {
                        "customer_id": int(row["customer_id"]),
                        "template_code": spec.template_code,
                        "variables": spec.variables(row),
                        "dedupe_key": spec.dedupe_key(row),
                        "entity_type": spec.entity_type,
                        "entity_id": int(row[spec.id_field]),
                        "due_on": str(row[spec.due_field]),
                    }
                )
    return run_customer_reminders(
        db, actor=actor, as_of=as_of, items=items, extra={"within_days": within_days}
    )


# Expiry generators live in notification_expiry; re-exported here so
# existing imports keep working.
from standfast.notification_credit import run_credit_reminders  # noqa: E402
from standfast.notification_expiry import (  # noqa: E402
    run_contract_reminders,
    run_policy_reminders,
    run_tender_reminders,
)
from standfast.notification_hp import run_hp_reminders  # noqa: E402
from standfast.notification_ops import run_ops_reminders  # noqa: E402

__all__ = [
    "run_contract_reminders",
    "run_credit_reminders",
    "run_hp_reminders",
    "run_ops_reminders",
    "run_policy_reminders",
    "run_tender_reminders",
]
