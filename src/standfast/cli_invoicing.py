"""CLI commands for invoices, payments and credit control.

Kept apart from :mod:`standfast.cli` and :mod:`standfast.cli_ops` so
each module stays readable; the main parser registers these
subcommands and offers every invocation here after the operations
commands. Returning :data:`NOT_HANDLED` means the command belongs to
another CLI module. All rules live in the domain services -- this
module only parses arguments (money as decimal text, tax as basis
points) and passes them through.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.analytics.core import customer_exposure
from standfast.cli_args import optional_date
from standfast.hire_invoicing import create_invoice_from_hire
from standfast.invoicing import (
    INVOICE_STATUSES,
    MANUAL_LINE_KINDS,
    add_invoice_line,
    create_invoice,
    issue_invoice,
    remove_invoice_line,
    void_invoice,
)
from standfast.money import parse_money
from standfast.payments import PAYMENT_METHODS, issue_credit_note, record_payment
from standfast.receivables import (
    ageing_report,
    customer_statement,
    get_invoice,
    list_invoices,
    overdue_invoices,
)
from standfast.settings import default_tax_rate_basis_points
from standfast.store import Database

NOT_HANDLED = object()


def _tax_and_terms(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--tax-rate-bp",
        type=int,
        help="tax rate bp, 2000 = 20%% (default: settings)",
    )
    parser.add_argument(
        "--payment-terms-days",
        type=int,
        help="days from issue to due date (default: the customer's terms)",
    )
    parser.add_argument("--notes")


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    invoice = sub.add_parser("invoice", help="invoices, payments and credit notes").add_subparsers(
        dest="subcommand", required=True
    )
    create = invoice.add_parser("create", help="create a draft invoice")
    create.add_argument("--customer-id", type=int, required=True)
    create.add_argument("--hire-id", type=int, help="link to a billable hire")
    create.add_argument("--contract-id", type=int, help="framework contract id")
    _tax_and_terms(create)
    from_hire = invoice.add_parser(
        "from-hire", help="draft an invoice from a hire (weeks, damage, loss, deposit)"
    )
    from_hire.add_argument("hire_id", type=int)
    from_hire.add_argument(
        "--no-deposit", action="store_true", help="do not apply the deposit held"
    )
    _tax_and_terms(from_hire)
    line = invoice.add_parser("add-line", help="add a manual or transport line to a draft")
    line.add_argument("invoice_id", type=int)
    line.add_argument("--description", required=True)
    line.add_argument("--quantity", type=int, required=True)
    line.add_argument("--unit-price", required=True, help="decimal amount per unit per week")
    line.add_argument("--kind", default="manual", choices=list(MANUAL_LINE_KINDS))
    line.add_argument("--weeks", type=int, default=1)
    remove = invoice.add_parser("remove-line", help="remove a line from a draft invoice")
    remove.add_argument("invoice_id", type=int)
    remove.add_argument("line_id", type=int)
    show = invoice.add_parser("show", help="show an invoice with lines and payments")
    show.add_argument("invoice_id", type=int)
    show.add_argument("--as-of", help="derive overdue status as of this ISO date")
    listing = invoice.add_parser("list", help="list invoices")
    listing.add_argument("--customer-id", type=int)
    listing.add_argument("--status", choices=list(INVOICE_STATUSES))
    listing.add_argument("--as-of", help="derive overdue status as of this ISO date")
    issue = invoice.add_parser("issue", help="issue a draft invoice, locking its lines")
    issue.add_argument("invoice_id", type=int)
    issue.add_argument("--date", help="issue date, ISO YYYY-MM-DD (default: today)")
    void = invoice.add_parser("void", help="void a draft or unpaid issued invoice")
    void.add_argument("invoice_id", type=int)
    void.add_argument("--reason", required=True)
    void.add_argument("--date", help="void date, ISO YYYY-MM-DD (default: today)")
    pay = invoice.add_parser("pay", help="record a payment (overpayment is refused)")
    pay.add_argument("invoice_id", type=int)
    pay.add_argument("--amount", required=True, help="decimal amount")
    pay.add_argument("--date", help="payment date, ISO YYYY-MM-DD (default: today)")
    pay.add_argument("--method", default="bank_transfer", choices=list(PAYMENT_METHODS))
    pay.add_argument("--reference", help="bank or card reference")
    credit = invoice.add_parser("credit-note", help="credit part of an issued invoice")
    credit.add_argument("invoice_id", type=int)
    credit.add_argument("--amount", required=True, help="decimal amount")
    credit.add_argument("--reason", required=True)
    credit.add_argument("--date", help="credit note date, ISO YYYY-MM-DD (default: today)")


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    ageing = report.add_parser("ageing", help="open invoice balances by age past due date")
    ageing.add_argument("--as-of", help="ISO date (default: today)")
    ageing.add_argument("--customer-id", type=int)
    exposure = report.add_parser(
        "exposure", help="customer credit exposure: live hires plus unpaid invoices"
    )
    exposure.add_argument("--as-of", help="ISO date (default: today)")
    overdue = report.add_parser("overdue-invoices", help="unpaid invoices past their due date")
    overdue.add_argument("--as-of", help="ISO date (default: today)")
    overdue.add_argument("--customer-id", type=int)


def dispatch(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Any:
    command, subcommand = args.command, getattr(args, "subcommand", None)

    if command == "invoice":
        if subcommand == "create":
            return create_invoice(
                db,
                actor=actor(args),
                customer_id=args.customer_id,
                hire_id=args.hire_id,
                tax_rate_basis_points=(
                    args.tax_rate_bp
                    if args.tax_rate_bp is not None
                    else default_tax_rate_basis_points(db)
                ),
                payment_terms_days=args.payment_terms_days,
                notes=args.notes,
                contract_id=args.contract_id,
            )
        if subcommand == "from-hire":
            return create_invoice_from_hire(
                db,
                actor=actor(args),
                hire_id=args.hire_id,
                tax_rate_basis_points=(
                    args.tax_rate_bp
                    if args.tax_rate_bp is not None
                    else default_tax_rate_basis_points(db)
                ),
                payment_terms_days=args.payment_terms_days,
                apply_deposit=not args.no_deposit,
                notes=args.notes,
            )
        if subcommand == "add-line":
            return add_invoice_line(
                db,
                actor=actor(args),
                invoice_id=args.invoice_id,
                description=args.description,
                quantity=args.quantity,
                unit_price_cents=parse_money(args.unit_price, field="unit price"),
                kind=args.kind,
                weeks=args.weeks,
            )
        if subcommand == "remove-line":
            return remove_invoice_line(
                db, actor=actor(args), invoice_id=args.invoice_id, line_id=args.line_id
            )
        if subcommand == "show":
            return get_invoice(db, args.invoice_id, as_of=optional_date(args.as_of, "as-of date"))
        if subcommand == "list":
            return list_invoices(
                db,
                customer_id=args.customer_id,
                status=args.status,
                as_of=optional_date(args.as_of, "as-of date"),
            )
        if subcommand == "issue":
            return issue_invoice(
                db,
                actor=actor(args),
                invoice_id=args.invoice_id,
                issued_on=optional_date(args.date, "issue date"),
            )
        if subcommand == "void":
            return void_invoice(
                db,
                actor=actor(args),
                invoice_id=args.invoice_id,
                reason=args.reason,
                voided_on=optional_date(args.date, "void date"),
            )
        if subcommand == "pay":
            return record_payment(
                db,
                actor=actor(args),
                invoice_id=args.invoice_id,
                amount_cents=parse_money(args.amount, field="payment amount"),
                paid_on=optional_date(args.date, "payment date"),
                method=args.method,
                reference=args.reference,
            )
        if subcommand == "credit-note":
            return issue_credit_note(
                db,
                actor=actor(args),
                invoice_id=args.invoice_id,
                amount_cents=parse_money(args.amount, field="credit note amount"),
                reason=args.reason,
                issued_on=optional_date(args.date, "credit note date"),
            )

    if command == "report":
        if subcommand == "ageing":
            return ageing_report(
                db,
                as_of=optional_date(args.as_of, "as-of date") or date.today(),
                customer_id=args.customer_id,
            )
        if subcommand == "exposure":
            return customer_exposure(db, as_of=optional_date(args.as_of, "as-of date"))
        if subcommand == "overdue-invoices":
            return overdue_invoices(
                db,
                as_of=optional_date(args.as_of, "as-of date") or date.today(),
                customer_id=args.customer_id,
            )

    if command == "customer" and subcommand == "statement":
        return customer_statement(
            db, args.customer_id, as_of=optional_date(args.as_of, "as-of date")
        )

    return NOT_HANDLED
