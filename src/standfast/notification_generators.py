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
nothing new.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

from standfast.errors import NotFoundError, StateError
from standfast.money import format_money
from standfast.notifications import (
    queue_notification,
    recipient_for,
)
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all, fetch_one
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
        customer = fetch_one(
            conn, "SELECT * FROM customers WHERE id = ?", (invoice["customer_id"],)
        )
        assert customer is not None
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
    actor = require_actor(actor)
    company = str(company_profile(db)["name"])
    result = _result()
    result["as_of"] = as_of.isoformat()
    result["stages_days"] = list(DUNNING_STAGES_DAYS)
    with db.transaction() as conn:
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
        customers = _customer_map(conn, {int(invoice["customer_id"]) for invoice in invoices})
        for invoice in invoices:
            balance = int(invoice["balance_cents"])
            if balance <= 0:
                continue
            days_overdue = (as_of - date.fromisoformat(str(invoice["due_on"]))).days
            customer = customers[int(invoice["customer_id"])]
            for stage in DUNNING_STAGES_DAYS:
                if days_overdue < stage:
                    continue
                _queue_for_customer(
                    conn,
                    db,
                    actor=actor,
                    customer=customer,
                    template_code="invoice_overdue",
                    variables={
                        "invoice_reference": invoice["reference"],
                        "company_name": company,
                        "customer_name": customer["name"],
                        "due_on": invoice["due_on"],
                        "balance": format_money(balance),
                    },
                    dedupe_key=f"invoice:{invoice['id']}:overdue:{stage}",
                    entity_type="invoice",
                    entity_id=int(invoice["id"]),
                    due_on=str(invoice["due_on"]),
                    result=result,
                )
    return result


def run_due_reminders(db: Database, *, actor: str, as_of: date, within_days: int = 7) -> Row:
    """Queue inspection-due, quote-expiring and delivery reminders."""
    actor = require_actor(actor)
    require_non_negative_int(within_days, field="within days")
    company = str(company_profile(db)["name"])
    horizon = (as_of + timedelta(days=within_days)).isoformat()
    result = _result()
    result["as_of"] = as_of.isoformat()
    result["within_days"] = within_days
    with db.transaction() as conn:
        inspections = fetch_all(
            conn,
            "SELECT h.id AS hire_id, h.reference, h.customer_id,"
            " COALESCE(latest.next_due_date, h.start_date) AS next_due_date"
            " FROM hires h"
            " LEFT JOIN (SELECT hire_id, MAX(next_due_date) AS next_due_date"
            "            FROM inspections GROUP BY hire_id) latest"
            "   ON latest.hire_id = h.id"
            " WHERE h.status = 'on_hire'"
            " AND COALESCE(latest.next_due_date, h.start_date) <= ?"
            " ORDER BY next_due_date, h.id",
            (horizon,),
        )
        customers = _customer_map(conn, {int(row["customer_id"]) for row in inspections})
        for row in inspections:
            customer = customers[int(row["customer_id"])]
            _queue_for_customer(
                conn,
                db,
                actor=actor,
                customer=customer,
                template_code="inspection_due",
                variables={
                    "hire_reference": row["reference"],
                    "company_name": company,
                    "customer_name": customer["name"],
                    "next_due_date": row["next_due_date"],
                },
                dedupe_key=f"hire:{row['hire_id']}:inspection:{row['next_due_date']}",
                entity_type="hire",
                entity_id=int(row["hire_id"]),
                due_on=str(row["next_due_date"]),
                result=result,
            )
        quotes = fetch_all(
            conn,
            "SELECT * FROM quotes WHERE status = 'sent'"
            " AND valid_until >= ? AND valid_until <= ? ORDER BY valid_until, id",
            (as_of.isoformat(), horizon),
        )
        customers = _customer_map(conn, {int(q["customer_id"]) for q in quotes})
        for quote in quotes:
            customer = customers[int(quote["customer_id"])]
            _queue_for_customer(
                conn,
                db,
                actor=actor,
                customer=customer,
                template_code="quote_expiring",
                variables={
                    "quote_reference": quote["reference"],
                    "company_name": company,
                    "customer_name": customer["name"],
                    "valid_until": quote["valid_until"],
                },
                dedupe_key=f"quote:{quote['id']}:expiring:{quote['valid_until']}",
                entity_type="quote",
                entity_id=int(quote["id"]),
                due_on=str(quote["valid_until"]),
                result=result,
            )
        deliveries = fetch_all(
            conn,
            "SELECT d.*, h.customer_id FROM deliveries d"
            " JOIN hires h ON h.id = d.hire_id"
            " WHERE d.status = 'planned' AND d.scheduled_date >= ?"
            " AND d.scheduled_date <= ? ORDER BY d.scheduled_date, d.id",
            (as_of.isoformat(), horizon),
        )
        customers = _customer_map(conn, {int(d["customer_id"]) for d in deliveries})
        for delivery in deliveries:
            customer = customers[int(delivery["customer_id"])]
            _queue_for_customer(
                conn,
                db,
                actor=actor,
                customer=customer,
                template_code="delivery_scheduled",
                variables={
                    "kind": delivery["kind"],
                    "delivery_reference": delivery["reference"],
                    "company_name": company,
                    "customer_name": customer["name"],
                    "scheduled_date": delivery["scheduled_date"],
                    "window_start": delivery["window_start"],
                    "window_end": delivery["window_end"],
                },
                dedupe_key=(f"delivery:{delivery['id']}:scheduled:{delivery['scheduled_date']}"),
                entity_type="delivery",
                entity_id=int(delivery["id"]),
                due_on=str(delivery["scheduled_date"]),
                result=result,
            )
    return result


def run_ops_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal reminders: stale timesheets, ageing transfers.

    A draft/rejected timesheet whose week has ended, and a submitted
    sheet awaiting approval for over three days, each queue once per
    status. Transfers in transit for over seven days queue once.
    Recipient is the company email setting; without one, reminders
    are counted as skipped, never queued to nowhere.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    week_ended_before = (as_of - timedelta(days=7)).isoformat()
    submitted_before = (as_of - timedelta(days=3)).isoformat()
    dispatched_before = (as_of - timedelta(days=7)).isoformat()
    with db.transaction() as conn:
        sheets = fetch_all(
            conn,
            "SELECT t.id, t.week_start, t.status, t.submitted_at,"
            " m.name AS member_name FROM timesheets t"
            " JOIN crew_members m ON m.id = t.member_id"
            " WHERE (t.status IN ('draft', 'rejected') AND t.week_start <= ?)"
            " OR (t.status = 'submitted' AND substr(t.submitted_at, 1, 10) <= ?)"
            " ORDER BY t.week_start, t.id",
            (week_ended_before, submitted_before),
        )
        transfers = fetch_all(
            conn,
            "SELECT o.id, o.reference, o.dispatched_at,"
            " fy.name AS from_yard, ty.name AS to_yard,"
            " SUM(l.quantity - l.received_quantity - l.variance_quantity)"
            "  AS in_transit_units"
            " FROM transfer_orders o"
            " JOIN yards fy ON fy.id = o.from_yard_id"
            " JOIN yards ty ON ty.id = o.to_yard_id"
            " JOIN transfer_order_lines l ON l.transfer_order_id = o.id"
            " WHERE o.status IN ('dispatched', 'part_received')"
            " AND substr(o.dispatched_at, 1, 10) <= ?"
            " GROUP BY o.id ORDER BY o.dispatched_at, o.id",
            (dispatched_before,),
        )
        if recipient is None:
            result["skipped_no_recipient"] += len(sheets) + len(transfers)
            return result
        for sheet in sheets:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="timesheet_overdue",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "timesheet_id": sheet["id"],
                    "member_name": sheet["member_name"],
                    "week_start": sheet["week_start"],
                    "status": sheet["status"],
                    "company_name": company,
                },
                dedupe_key=f"timesheet:{sheet['id']}:overdue:{sheet['status']}",
                entity_type="timesheet",
                entity_id=int(sheet["id"]),
                due_on=as_of.isoformat(),
            )
            _tally(result, queued)
        for transfer in transfers:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="transfer_ageing",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "transfer_reference": transfer["reference"],
                    "from_yard": transfer["from_yard"],
                    "to_yard": transfer["to_yard"],
                    "in_transit_units": transfer["in_transit_units"],
                    "dispatched_at": str(transfer["dispatched_at"])[:10],
                    "company_name": company,
                },
                dedupe_key=f"transfer:{transfer['id']}:ageing",
                entity_type="transfer_order",
                entity_id=int(transfer["id"]),
                due_on=as_of.isoformat(),
            )
            _tally(result, queued)
    return result


CONTRACT_REMINDER_STAGES_DAYS = (90, 30, 7)
POLICY_REMINDER_STAGES_DAYS = (90, 30, 7)


def _stages_due(days_remaining: int, stages: tuple[int, ...]) -> list[int]:
    """Stages already reached: a record inside the last stage queues
    every stage it missed, each as a distinct record."""
    return [stage for stage in stages if days_remaining <= stage]


def run_contract_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue framework-contract expiry reminders at 90/30/7 days out.

    One notification per contract per stage (dedupe key), honouring
    opt-outs and missing recipients with counted skips, exactly like
    dunning. A contract already inside the 7-day stage queues every
    stage it missed, each as a distinct record.
    """
    actor = require_actor(actor)
    company = str(company_profile(db)["name"])
    result = _result()
    result["as_of"] = as_of.isoformat()
    horizon = (as_of + timedelta(days=max(CONTRACT_REMINDER_STAGES_DAYS))).isoformat()
    with db.transaction() as conn:
        contracts = fetch_all(
            conn,
            "SELECT c.*, cu.name AS customer_name FROM contracts c"
            " JOIN customers cu ON cu.id = c.customer_id"
            " WHERE c.status = 'active' AND c.ends_on >= ? AND c.ends_on <= ?"
            " ORDER BY c.ends_on, c.id",
            (as_of.isoformat(), horizon),
        )
        customers = _customer_map(conn, {int(row["customer_id"]) for row in contracts})
        for contract in contracts:
            days_remaining = (date.fromisoformat(str(contract["ends_on"])) - as_of).days
            for stage in _stages_due(days_remaining, CONTRACT_REMINDER_STAGES_DAYS):
                _queue_for_customer(
                    conn,
                    db,
                    actor=actor,
                    customer=customers[int(contract["customer_id"])],
                    template_code="contract_expiring",
                    variables={
                        "customer_name": contract["customer_name"],
                        "contract_reference": contract["reference"],
                        "contract_title": contract["title"],
                        "ends_on": contract["ends_on"],
                        "company_name": company,
                    },
                    dedupe_key=f"contract:{contract['id']}:expiring:{stage}",
                    entity_type="contract",
                    entity_id=int(contract["id"]),
                    due_on=str(contract["ends_on"]),
                    result=result,
                )
    return result


def run_policy_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal policy-expiry reminders at 90/30/7 days out,
    plus one lapsed reminder per kind left without cover.

    Recipient is the company email setting; without one, reminders
    are counted as skipped, never queued to nowhere. A policy that
    was renewed (a successor of the same kind in force) does not
    queue a lapsed reminder.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    horizon = (as_of + timedelta(days=max(POLICY_REMINDER_STAGES_DAYS))).isoformat()
    with db.transaction() as conn:
        policies = fetch_all(
            conn,
            "SELECT * FROM insurance_policies WHERE status = 'active'"
            " AND valid_to >= ? AND valid_to <= ? ORDER BY valid_to, id",
            (as_of.isoformat(), horizon),
        )
        lapsed = fetch_all(
            conn,
            "SELECT p.* FROM insurance_policies p WHERE p.status = 'active'"
            " AND p.valid_to < ? AND NOT EXISTS ("
            "  SELECT 1 FROM insurance_policies q WHERE q.kind = p.kind"
            "  AND q.status = 'active' AND q.valid_from <= ? AND q.valid_to >= ?)"
            " ORDER BY p.valid_to, p.id",
            (as_of.isoformat(), as_of.isoformat(), as_of.isoformat()),
        )
        # One lapsed reminder per kind: the most recently expired policy.
        latest_lapsed: dict[str, Row] = {}
        for policy in lapsed:
            latest_lapsed[str(policy["kind"])] = policy
        if recipient is None:
            result["skipped_no_recipient"] += len(policies) + len(latest_lapsed)
            return result
        for policy in policies:
            days_remaining = (date.fromisoformat(str(policy["valid_to"])) - as_of).days
            for stage in _stages_due(days_remaining, POLICY_REMINDER_STAGES_DAYS):
                queued = queue_notification(
                    conn,
                    db,
                    actor=actor,
                    template_code="policy_expiring",
                    customer_id=None,
                    recipient=recipient,
                    channel="email",
                    variables={
                        "policy_reference": policy["reference"],
                        "policy_kind": policy["kind"],
                        "insurer": policy["insurer"],
                        "valid_to": policy["valid_to"],
                        "company_name": company,
                    },
                    dedupe_key=f"policy:{policy['id']}:expiring:{stage}",
                    entity_type="insurance_policy",
                    entity_id=int(policy["id"]),
                    due_on=str(policy["valid_to"]),
                )
                _tally(result, queued)
        for policy in latest_lapsed.values():
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="policy_expiring",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "policy_reference": policy["reference"],
                    "policy_kind": policy["kind"],
                    "insurer": policy["insurer"],
                    "valid_to": policy["valid_to"],
                    "company_name": company,
                },
                dedupe_key=f"policy:{policy['id']}:lapsed",
                entity_type="insurance_policy",
                entity_id=int(policy["id"]),
                due_on=str(policy["valid_to"]),
            )
            _tally(result, queued)
    return result
