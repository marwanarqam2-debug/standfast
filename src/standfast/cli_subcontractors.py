"""CLI commands for subcontractors, work orders and their invoices."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    optional_date,
    reason_arg,
    text_arg,
)
from standfast.money import parse_money
from standfast.subcontractor_capacity import capacity_calendar, set_capacity
from standfast.subcontractor_depth import (
    DEFECT_SEVERITIES,
    DEFECT_STATUSES,
    RATE_KINDS,
    RATE_STATUSES,
    add_rate,
    issue_from_rate,
    list_defects,
    list_rates,
    raise_defect,
    rate_lookup,
    resolve_defect,
    retire_rate,
)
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
from standfast.subcontractor_scorecard import preferred_suppliers, subcontractor_scorecard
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
            text_arg("--name", required=True),
            text_arg("--trade", required=True),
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
            id_arg("subcontractor_id"),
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
            id_arg("subcontractor_id"),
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
        (id_arg("subcontractor_id"), reason_arg()),
    ),
    (
        "rate-add",
        "add a framework rate with a validity window",
        (
            int_arg("--subcontractor-id", required=True),
            ("--rate-kind", {"choices": list(RATE_KINDS), "required": True}),
            text_arg("--description", required=True),
            ("--rate", {"required": True, "help": "decimal amount"}),
            ("--valid-from", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--valid-to", {"help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "rates",
        "list framework rates",
        (
            int_arg("--subcontractor-id"),
            ("--status", {"choices": list(RATE_STATUSES)}),
            ("--rate-kind", {"choices": list(RATE_KINDS)}),
        ),
    ),
    ("rate-retire", "retire a framework rate", (id_arg("rate_id"),)),
    (
        "rate-lookup",
        "the framework rate covering a date",
        (
            int_arg("--subcontractor-id", required=True),
            ("--rate-kind", {"choices": list(RATE_KINDS), "required": True}),
            ("--on-date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            text_arg("--description"),
        ),
    ),
    (
        "capacity-set",
        "state crews available on a date",
        (
            int_arg("--subcontractor-id", required=True),
            ("--capacity-date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            int_arg("--crews-available", required=True),
            text_arg("--notes"),
        ),
    ),
    (
        "capacity",
        "capacity calendar beside issued work",
        (
            ("--date-from", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--date-to", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "defect-raise",
        "raise a defect against a work order",
        (
            int_arg("--work-order-id", required=True),
            ("--severity", {"choices": list(DEFECT_SEVERITIES), "required": True}),
            text_arg("--description", required=True),
            ("--raised-on", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "defect-resolve",
        "resolve a defect with a stated resolution",
        (
            id_arg("defect_id"),
            ("--resolved-on", {"required": True, "help": "ISO YYYY-MM-DD"}),
            text_arg("--resolution", required=True),
        ),
    ),
    (
        "defects",
        "list subcontractor defects",
        (
            int_arg("--subcontractor-id"),
            ("--status", {"choices": list(DEFECT_STATUSES)}),
            ("--severity", {"choices": list(DEFECT_SEVERITIES)}),
        ),
    ),
    (
        "issue-from-rate",
        "issue a work order priced from the framework rate",
        (
            int_arg("--subcontractor-id", required=True),
            ("--rate-kind", {"choices": list(RATE_KINDS), "required": True}),
            text_arg("--description", required=True),
            int_arg("--quantity", required=True),
            ("--scheduled-date", {"required": True, "help": "ISO YYYY-MM-DD"}),
            int_arg("--hire-id"),
            int_arg("--job-id"),
            text_arg("--work-description"),
        ),
    ),
    ("scorecard", "performance scorecard for one firm", (id_arg("subcontractor_id"),)),
    ("preferred", "preferred suppliers ranked by score", (text_arg("--trade"),)),
)

_WORK_ORDER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "issue",
        "issue a work order at an agreed price",
        (
            int_arg("--subcontractor-id", required=True),
            text_arg("--description", required=True),
            ("--agreed-price", {"required": True, "help": "decimal amount"}),
            ("--scheduled", {"required": True, "help": "ISO YYYY-MM-DD"}),
            int_arg("--job-id"),
            int_arg("--hire-id"),
        ),
    ),
    ("show", "show a work order and its invoice", (id_arg("work_order_id"),)),
    (
        "list",
        "list work orders",
        (
            ("--status", {"choices": list(WORK_ORDER_STATUSES)}),
            int_arg("--subcontractor-id"),
        ),
    ),
    (
        "start",
        "start a work order",
        (
            id_arg("work_order_id"),
            ("--started", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "complete",
        "sign off completion (not the issuer)",
        (
            id_arg("work_order_id"),
            ("--completed", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "cancel",
        "cancel an open work order",
        (id_arg("work_order_id"), reason_arg()),
    ),
)

_SUB_INVOICE_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "receive",
        "record an invoice against a work order",
        (
            int_arg("--work-order-id", required=True),
            text_arg("--their-reference", required=True),
            ("--amount", {"required": True, "help": "decimal amount"}),
            ("--received", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--due", {"required": True, "help": "ISO YYYY-MM-DD"}),
        ),
    ),
    ("show", "show a subcontractor invoice", (id_arg("invoice_id"),)),
    (
        "list",
        "list subcontractor invoices",
        (
            ("--status", {"choices": list(SUB_INVOICE_STATUSES)}),
            int_arg("--subcontractor-id"),
        ),
    ),
    (
        "match",
        "three-way match against the work order",
        (
            id_arg("invoice_id"),
            ("--tolerance", {"default": "0", "help": "decimal variance tolerance"}),
        ),
    ),
    ("approve", "approve a matched invoice for payment", (id_arg("invoice_id"),)),
    (
        "pay",
        "pay an approved invoice",
        (id_arg("invoice_id"), ("--paid", {"required": True, "help": "ISO YYYY-MM-DD"})),
    ),
    (
        "reject",
        "reject an invoice with a reason",
        (id_arg("invoice_id"), reason_arg()),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "subcontractor-spend",
        "committed/invoiced/paid by firm",
        (int_arg("--year", required=True),),
    ),
    (
        "subcontractor-expiry",
        "insurance/certification expiry watch",
        (
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
            int_arg("--within-days", default=30),
        ),
    ),
)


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
    ("subcontractor", "show"): bind(get_subcontractor, today_dates=("as_of",)),
    ("subcontractor", "list"): bind(list_subcontractors, today_dates=("as_of",)),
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
    ("subcontractor", "suspend"): bind(suspend_subcontractor),
    ("subcontractor", "rate-add"): bind(
        add_rate,
        required_dates=("valid_from",),
        dates=("valid_to",),
        money=("rate_cents",),
        rename={"rate_cents": "rate"},
    ),
    ("subcontractor", "rates"): bind(list_rates),
    ("subcontractor", "rate-retire"): bind(retire_rate),
    ("subcontractor", "rate-lookup"): bind(rate_lookup, required_dates=("on_date",)),
    ("subcontractor", "capacity-set"): bind(set_capacity, required_dates=("capacity_date",)),
    ("subcontractor", "capacity"): bind(capacity_calendar, required_dates=("date_from", "date_to")),
    ("subcontractor", "defect-raise"): bind(raise_defect, required_dates=("raised_on",)),
    ("subcontractor", "defect-resolve"): bind(resolve_defect, required_dates=("resolved_on",)),
    ("subcontractor", "defects"): bind(list_defects),
    ("subcontractor", "issue-from-rate"): bind(issue_from_rate, required_dates=("scheduled_date",)),
    ("subcontractor", "scorecard"): bind(subcontractor_scorecard),
    ("subcontractor", "preferred"): bind(preferred_suppliers),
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
    ("work-order", "show"): bind(get_work_order),
    ("work-order", "list"): bind(list_work_orders),
    ("work-order", "start"): bind(
        start_work_order, required_dates=("started_on",), rename={"started_on": "started"}
    ),
    ("work-order", "complete"): bind(
        complete_work_order, required_dates=("completed_on",), rename={"completed_on": "completed"}
    ),
    ("work-order", "cancel"): bind(cancel_work_order),
    ("sub-invoice", "receive"): lambda db, args, actor: receive_invoice(
        db,
        actor=actor(args),
        work_order_id=args.work_order_id,
        their_reference=args.their_reference,
        amount_cents=parse_money(args.amount, field="invoice amount"),
        received_on=parse_date(args.received, field="received date"),
        due_on=parse_date(args.due, field="due date"),
    ),
    ("sub-invoice", "show"): bind(get_invoice),
    ("sub-invoice", "list"): bind(list_invoices),
    ("sub-invoice", "match"): lambda db, args, actor: match_invoice(
        db,
        actor=actor(args),
        invoice_id=args.invoice_id,
        tolerance_cents=parse_money(args.tolerance, field="tolerance"),
    ),
    ("sub-invoice", "approve"): bind(approve_invoice),
    ("sub-invoice", "pay"): bind(
        pay_invoice, required_dates=("paid_on",), rename={"paid_on": "paid"}
    ),
    ("sub-invoice", "reject"): bind(reject_invoice),
    ("report", "subcontractor-spend"): bind(subcontractor_spend_report),
    ("report", "subcontractor-expiry"): bind(subcontractor_expiry_report, today_dates=("as_of",)),
}


register, register_reports, dispatch = cli_module(
    groups=(
        ("subcontractor", "subcontractor firms", _SUBCONTRACTOR_COMMANDS),
        ("work-order", "subcontractor work orders", _WORK_ORDER_COMMANDS),
        ("sub-invoice", "subcontractor invoices", _SUB_INVOICE_COMMANDS),
    ),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
