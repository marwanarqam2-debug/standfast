"""CLI commands for subcontractors, work orders and their invoices."""

from __future__ import annotations

import argparse

from standfast.cli_args import Handler, date_or_today, make_dispatch, optional_date
from standfast.money import parse_money
from standfast.subcontractor_invoices import (
    SUB_INVOICE_STATUSES,
    approve_invoice,
    get_invoice,
    list_invoices,
    match_invoice,
    pay_invoice,
    receive_invoice,
    reject_invoice,
)
from standfast.subcontractor_reports import (
    subcontractor_expiry_report,
    subcontractor_spend_report,
)
from standfast.subcontractor_work import (
    WORK_ORDER_STATUSES,
    cancel_work_order,
    complete_work_order,
    get_work_order,
    issue_work_order,
    list_work_orders,
    start_work_order,
)
from standfast.subcontractors import (
    SUBCONTRACTOR_STATUSES,
    create_subcontractor,
    get_subcontractor,
    list_subcontractors,
    suspend_subcontractor,
    update_subcontractor,
)
from standfast.validate import parse_date


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    firm = sub.add_parser("subcontractor", help="subcontractor firms").add_subparsers(
        dest="subcommand", required=True
    )
    create = firm.add_parser("create", help="record a subcontractor")
    create.add_argument("--name", required=True)
    create.add_argument("--trade", required=True)
    create.add_argument("--day-rate", default="0", help="decimal amount")
    create.add_argument("--contact-name")
    create.add_argument("--email")
    create.add_argument("--phone")
    create.add_argument("--insurance-expires", help="ISO YYYY-MM-DD")
    create.add_argument("--certification")
    create.add_argument("--certification-expires", help="ISO YYYY-MM-DD")
    create.add_argument("--notes")
    show = firm.add_parser("show", help="show a firm with work orders and invoices")
    show.add_argument("subcontractor_id", type=int)
    show.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    listing = firm.add_parser("list", help="list subcontractors")
    listing.add_argument("--status", choices=list(SUBCONTRACTOR_STATUSES))
    listing.add_argument("--trade")
    listing.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    update = firm.add_parser("update", help="update rates and expiry dates")
    update.add_argument("subcontractor_id", type=int)
    update.add_argument("--day-rate", help="decimal amount")
    update.add_argument("--insurance-expires", help="ISO YYYY-MM-DD")
    update.add_argument("--certification")
    update.add_argument("--certification-expires", help="ISO YYYY-MM-DD")
    update.add_argument("--email")
    update.add_argument("--phone")
    suspend = firm.add_parser("suspend", help="suspend a firm with a reason")
    suspend.add_argument("subcontractor_id", type=int)
    suspend.add_argument("--reason", required=True)

    order = sub.add_parser("work-order", help="subcontractor work orders").add_subparsers(
        dest="subcommand", required=True
    )
    issue = order.add_parser("issue", help="issue a work order at an agreed price")
    issue.add_argument("--subcontractor-id", type=int, required=True)
    issue.add_argument("--description", required=True)
    issue.add_argument("--agreed-price", required=True, help="decimal amount")
    issue.add_argument("--scheduled", required=True, help="ISO YYYY-MM-DD")
    issue.add_argument("--job-id", type=int)
    issue.add_argument("--hire-id", type=int)
    order_show = order.add_parser("show", help="show a work order and its invoice")
    order_show.add_argument("work_order_id", type=int)
    order_list = order.add_parser("list", help="list work orders")
    order_list.add_argument("--status", choices=list(WORK_ORDER_STATUSES))
    order_list.add_argument("--subcontractor-id", type=int)
    start = order.add_parser("start", help="start a work order")
    start.add_argument("work_order_id", type=int)
    start.add_argument("--started", required=True, help="ISO YYYY-MM-DD")
    complete = order.add_parser("complete", help="sign off completion (not the issuer)")
    complete.add_argument("work_order_id", type=int)
    complete.add_argument("--completed", required=True, help="ISO YYYY-MM-DD")
    cancel = order.add_parser("cancel", help="cancel an open work order")
    cancel.add_argument("work_order_id", type=int)
    cancel.add_argument("--reason", required=True)

    invoice = sub.add_parser("sub-invoice", help="subcontractor invoices").add_subparsers(
        dest="subcommand", required=True
    )
    receive = invoice.add_parser("receive", help="record an invoice against a work order")
    receive.add_argument("--work-order-id", type=int, required=True)
    receive.add_argument("--their-reference", required=True)
    receive.add_argument("--amount", required=True, help="decimal amount")
    receive.add_argument("--received", required=True, help="ISO YYYY-MM-DD")
    receive.add_argument("--due", required=True, help="ISO YYYY-MM-DD")
    invoice_show = invoice.add_parser("show", help="show a subcontractor invoice")
    invoice_show.add_argument("invoice_id", type=int)
    invoice_list = invoice.add_parser("list", help="list subcontractor invoices")
    invoice_list.add_argument("--status", choices=list(SUB_INVOICE_STATUSES))
    invoice_list.add_argument("--subcontractor-id", type=int)
    match = invoice.add_parser("match", help="three-way match against the work order")
    match.add_argument("invoice_id", type=int)
    match.add_argument("--tolerance", default="0", help="decimal variance tolerance")
    approve = invoice.add_parser("approve", help="approve a matched invoice for payment")
    approve.add_argument("invoice_id", type=int)
    pay = invoice.add_parser("pay", help="pay an approved invoice")
    pay.add_argument("invoice_id", type=int)
    pay.add_argument("--paid", required=True, help="ISO YYYY-MM-DD")
    reject = invoice.add_parser("reject", help="reject an invoice with a reason")
    reject.add_argument("invoice_id", type=int)
    reject.add_argument("--reason", required=True)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    spend = report.add_parser("subcontractor-spend", help="committed/invoiced/paid by firm")
    spend.add_argument("--year", type=int, required=True)
    expiry = report.add_parser("subcontractor-expiry", help="insurance/certification expiry watch")
    expiry.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    expiry.add_argument("--within-days", type=int, default=30)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("subcontractor", "create"): lambda db, args, actor: create_subcontractor(
        db,
        actor=actor(args),
        name=args.name,
        trade=args.trade,
        day_rate_cents=parse_money(args.day_rate, field="day rate"),
        contact_name=args.contact_name,
        email=args.email,
        phone=args.phone,
        insurance_expires_on=optional_date(args.insurance_expires, "insurance expiry"),
        certification=args.certification,
        certification_expires_on=optional_date(args.certification_expires, "certification expiry"),
        notes=args.notes,
    ),
    ("subcontractor", "show"): lambda db, args, actor: get_subcontractor(
        db, args.subcontractor_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("subcontractor", "list"): lambda db, args, actor: list_subcontractors(
        db, status=args.status, trade=args.trade, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("subcontractor", "update"): lambda db, args, actor: update_subcontractor(
        db,
        actor=actor(args),
        subcontractor_id=args.subcontractor_id,
        day_rate_cents=(parse_money(args.day_rate, field="day rate") if args.day_rate else None),
        insurance_expires_on=optional_date(args.insurance_expires, "insurance expiry"),
        certification=args.certification,
        certification_expires_on=optional_date(args.certification_expires, "certification expiry"),
        email=args.email,
        phone=args.phone,
    ),
    ("subcontractor", "suspend"): lambda db, args, actor: suspend_subcontractor(
        db, actor=actor(args), subcontractor_id=args.subcontractor_id, reason=args.reason
    ),
    ("work-order", "issue"): lambda db, args, actor: issue_work_order(
        db,
        actor=actor(args),
        subcontractor_id=args.subcontractor_id,
        description=args.description,
        agreed_price_cents=parse_money(args.agreed_price, field="agreed price"),
        scheduled_date=parse_date(args.scheduled, field="scheduled date"),
        job_id=args.job_id,
        hire_id=args.hire_id,
    ),
    ("work-order", "show"): lambda db, args, actor: get_work_order(db, args.work_order_id),
    ("work-order", "list"): lambda db, args, actor: list_work_orders(
        db, status=args.status, subcontractor_id=args.subcontractor_id
    ),
    ("work-order", "start"): lambda db, args, actor: start_work_order(
        db,
        actor=actor(args),
        work_order_id=args.work_order_id,
        started_on=parse_date(args.started, field="started date"),
    ),
    ("work-order", "complete"): lambda db, args, actor: complete_work_order(
        db,
        actor=actor(args),
        work_order_id=args.work_order_id,
        completed_on=parse_date(args.completed, field="completed date"),
    ),
    ("work-order", "cancel"): lambda db, args, actor: cancel_work_order(
        db, actor=actor(args), work_order_id=args.work_order_id, reason=args.reason
    ),
    ("sub-invoice", "receive"): lambda db, args, actor: receive_invoice(
        db,
        actor=actor(args),
        work_order_id=args.work_order_id,
        their_reference=args.their_reference,
        amount_cents=parse_money(args.amount, field="invoice amount"),
        received_on=parse_date(args.received, field="received date"),
        due_on=parse_date(args.due, field="due date"),
    ),
    ("sub-invoice", "show"): lambda db, args, actor: get_invoice(db, args.invoice_id),
    ("sub-invoice", "list"): lambda db, args, actor: list_invoices(
        db, status=args.status, subcontractor_id=args.subcontractor_id
    ),
    ("sub-invoice", "match"): lambda db, args, actor: match_invoice(
        db,
        actor=actor(args),
        invoice_id=args.invoice_id,
        tolerance_cents=parse_money(args.tolerance, field="tolerance"),
    ),
    ("sub-invoice", "approve"): lambda db, args, actor: approve_invoice(
        db, actor=actor(args), invoice_id=args.invoice_id
    ),
    ("sub-invoice", "pay"): lambda db, args, actor: pay_invoice(
        db,
        actor=actor(args),
        invoice_id=args.invoice_id,
        paid_on=parse_date(args.paid, field="paid date"),
    ),
    ("sub-invoice", "reject"): lambda db, args, actor: reject_invoice(
        db, actor=actor(args), invoice_id=args.invoice_id, reason=args.reason
    ),
    ("report", "subcontractor-spend"): lambda db, args, actor: subcontractor_spend_report(
        db, year=args.year
    ),
    ("report", "subcontractor-expiry"): lambda db, args, actor: subcontractor_expiry_report(
        db, as_of=date_or_today(args.as_of, "as-of"), within_days=args.within_days
    ),
}

dispatch = make_dispatch(_HANDLERS)
