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

from standfast.credit import credit_watchlist
from standfast.errors import NotFoundError, StateError
from standfast.money import format_money
from standfast.notifications import (
    queue_notification,
    recipient_for,
)
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.tagged_reports import missing_tagged_units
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
    """Queue internal reminders: stale timesheets, ageing transfers,
    subcontractor insurance expiring within 30 days (or lapsed), and
    cross-hire still on hand past its period end.

    A draft/rejected timesheet whose week has ended, and a submitted
    sheet awaiting approval for over three days, each queue once per
    status. Transfers in transit for over seven days queue once.
    Subcontractor insurance queues once per expiry date, cross-hire
    once per period end, so a renewal or extension re-arms the
    reminder instead of being swallowed by the old dedupe key.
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
    insurance_horizon = (as_of + timedelta(days=30)).isoformat()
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
        subcontractors = fetch_all(
            conn,
            "SELECT id, reference, name, trade, insurance_expires_on"
            " FROM subcontractors WHERE status = 'active'"
            " AND insurance_expires_on IS NOT NULL"
            " AND insurance_expires_on <= ?"
            " ORDER BY insurance_expires_on, id",
            (insurance_horizon,),
        )
        cross_hires = fetch_all(
            conn,
            "SELECT o.id, o.reference, o.supplier_name, o.period_to,"
            " c.sku AS sku,"
            " o.received_quantity - o.returned_quantity"
            "  - o.written_off_quantity AS units_on_hand"
            " FROM cross_hire_orders o"
            " JOIN components c ON c.id = o.component_id"
            " WHERE o.status IN ('part_received', 'received', 'part_returned')"
            " AND o.period_to < ?"
            " AND o.received_quantity - o.returned_quantity"
            "     - o.written_off_quantity > 0"
            " ORDER BY o.period_to, o.id",
            (as_of.isoformat(),),
        )
        if recipient is None:
            result["skipped_no_recipient"] += (
                len(sheets) + len(transfers) + len(subcontractors) + len(cross_hires)
            )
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
        for firm in subcontractors:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="subcontractor_insurance_expiring",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "subcontractor_reference": firm["reference"],
                    "subcontractor_name": firm["name"],
                    "trade": firm["trade"],
                    "insurance_expires_on": firm["insurance_expires_on"],
                    "company_name": company,
                },
                dedupe_key=(f"subcontractor:{firm['id']}:insurance:{firm['insurance_expires_on']}"),
                entity_type="subcontractor",
                entity_id=int(firm["id"]),
                due_on=str(firm["insurance_expires_on"]),
            )
            _tally(result, queued)
        for order in cross_hires:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="cross_hire_overdue",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "cross_hire_reference": order["reference"],
                    "supplier_name": order["supplier_name"],
                    "units_on_hand": order["units_on_hand"],
                    "sku": order["sku"],
                    "period_to": order["period_to"],
                    "company_name": company,
                },
                dedupe_key=f"cross_hire:{order['id']}:overdue:{order['period_to']}",
                entity_type="cross_hire_order",
                entity_id=int(order["id"]),
                due_on=str(order["period_to"]),
            )
            _tally(result, queued)
    return result


def run_credit_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal credit-watch and missing-tag reminders.

    Watchlist reminders dedupe per customer per calendar month, so
    the monthly review queues once and a customer still on the list
    next month queues again. Missing tagged units dedupe per unit
    per hire expected-end, so extending the hire re-arms the chase.
    Recipient is the company email setting; without one, reminders
    are counted as skipped, never queued to nowhere.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    watchlist = credit_watchlist(db, as_of=as_of)
    missing = missing_tagged_units(db, as_of=as_of)
    if recipient is None:
        result["skipped_no_recipient"] += len(watchlist) + len(missing)
        return result
    month = as_of.isoformat()[:7]
    with db.transaction() as conn:
        for row in watchlist:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="credit_watchlist",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "customer_name": row["customer_name"],
                    "score": row["score"],
                    "band": row["band"],
                    "reasons": ", ".join(row["reasons"]),
                    "outstanding": format_money(int(row["outstanding_cents"])),
                    "recommended_limit": format_money(int(row["recommended_limit_cents"])),
                    "company_name": company,
                },
                dedupe_key=f"credit:{row['customer_id']}:watch:{month}",
                entity_type="customer",
                entity_id=int(row["customer_id"]),
                due_on=as_of.isoformat(),
            )
            _tally(result, queued)
        for unit in missing:
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="tagged_missing",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "tag_code": unit["code"],
                    "sku": unit["sku"],
                    "hire_reference": unit["hire_reference"],
                    "expected_end_date": unit["expected_end_date"],
                    "company_name": company,
                },
                dedupe_key=(f"tagged:{unit['id']}:missing:{unit['expected_end_date']}"),
                entity_type="tagged_unit",
                entity_id=int(unit["id"]),
                due_on=str(unit["expected_end_date"]),
            )
            _tally(result, queued)
    return result


# Expiry generators live in notification_expiry; re-exported here so
# existing imports keep working.
from standfast.notification_expiry import (  # noqa: E402
    run_contract_reminders,
    run_policy_reminders,
    run_tender_reminders,
)

__all__ = ["run_contract_reminders", "run_policy_reminders", "run_tender_reminders"]
