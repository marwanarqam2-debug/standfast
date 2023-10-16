"""CLI commands for subcontractors, work orders and their invoices."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
    optional_date,
)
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

_SUBCONTRACTOR_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "record a subcontractor",
        (
            ("--name", {"required": True}),
            ("--trade", {"required": True}),
            ("--day-rate", {"default": "0", "help": "decimal amount"}),
            ("--contact-name", {}),
            ("--email", {}),
            ("--phone", {}),
            ("--insurance-expires", {"help": "ISO YYYY-MM-DD"}),
            ("--certification", {}),
            ("--certification-expires", {"help": "ISO YYYY-MM-DD"}),
            ("--notes", {}),
        ),
    ),
    (
        "show",
        "show a firm with work orders and invoices",
        (
            ("subcontractor_id", {"type": int}),
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "list",
        "list subcontractors",
        (
            ("--status", {"choices": list(SUBCONTRACTOR_STATUSES)}),
            ("--trade", {}),
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "update",
        "update rates and expiry dates",
        (
            ("subcontractor_id", {"type": int}),
            ("--day-rate", {"help": "decimal amount"}),
            ("--insurance-expires", {"help": "ISO YYYY-MM-DD"}),
            ("--certification", {}),
            ("--certification-expires", {"help": "ISO YYYY-MM-DD"}),
            ("--email", {}),
            ("--phone", {}),
        ),
    ),
    (
        "suspend",
        "suspend a firm with a reason",
        (("subcontractor_id", {"type": int}), ("--reason", {"required": True})),
    ),
)

_WORK_ORDER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "issue",
        "issue a work order at an agreed price",
        (
            ("--subcontractor-id", {"type": int, "required": True}),
            ("--description", {"required": True}),
            ("--agreed-price", {"required": True, "help": "decimal amount"}),
            ("--scheduled", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--job-id", {"type": int}),
            ("--hire-id", {"type": int}),
        ),
    ),
    ("show", "show a work order and its invoice", (("work_order_id", {"type": int}),)),
    (
        "list",
        "list work orders",
        (
            ("--status", {"choices": list(WORK_ORDER_STATUSES)}),
            ("--subcontractor-id", {"type": int}),
        ),
    ),
    (
        "start",
        "start a work order",
        (
            ("work_order_id", {"type": int}),
            ("--started", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "complete",
        "sign off completion (not the issuer)",
        (
            ("work_order_id", {"type": int}),
            ("--completed", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "cancel",
        "cancel an open work order",
        (("work_order_id", {"type": int}), ("--reason", {"required": True})),
    ),
)

_SUB_INVOICE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "receive",
        "record an invoice against a work order",
        (
            ("--work-order-id", {"type": int, "required": True}),
            ("--their-reference", {"required": True}),
            ("--amount", {"required": True, "help": "decimal amount"}),
            ("--received", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--due", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    ("show", "show a subcontractor invoice", (("invoice_id", {"type": int}),)),
    (
        "list",
        "list subcontractor invoices",
        (
            ("--status", {"choices": list(SUB_INVOICE_STATUSES)}),
            ("--subcontractor-id", {"type": int}),
        ),
    ),
    (
        "match",
        "three-way match against the work order",
        (
            ("invoice_id", {"type": int}),
            ("--tolerance", {"default": "0", "help": "decimal variance tolerance"}),
        ),
    ),
    ("approve", "approve a matched invoice for payment", (("invoice_id", {"type": int}),)),
    (
        "pay",
        "pay an approved invoice",
        (("invoice_id", {"type": int}), ("--paid", {"required": True, "help": "ISO YYYY-MM-DD"})),
    ),
    (
        "reject",
        "reject an invoice with a reason",
        (("invoice_id", {"type": int}), ("--reason", {"required": True})),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "subcontractor-spend",
        "committed/invoiced/paid by firm",
        (("--year", {"type": int, "required": True}),),
    ),
    (
        "subcontractor-expiry",
        "insurance/certification expiry watch",
        (
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
            ("--within-days", {"type": int, "default": 30}),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "subcontractor", "subcontractor firms", _SUBCONTRACTOR_COMMANDS)
    add_group(sub, "work-order", "subcontractor work orders", _WORK_ORDER_COMMANDS)
    add_group(sub, "sub-invoice", "subcontractor invoices", _SUB_INVOICE_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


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
