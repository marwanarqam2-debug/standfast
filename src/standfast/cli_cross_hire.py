"""CLI commands for cross-hire orders."""

from __future__ import annotations

import argparse

from standfast.cli_args import Handler, date_or_today, make_dispatch
from standfast.cross_hire import (
    CROSS_HIRE_STATUSES,
    cancel_cross_hire,
    create_cross_hire,
    extend_cross_hire,
    get_cross_hire,
    list_cross_hire,
    receive_cross_hire,
    return_cross_hire,
)
from standfast.cross_hire_reports import (
    cross_hire_exposure_report,
    cross_hire_margin_report,
    cross_hire_overdue_report,
)
from standfast.money import parse_money
from standfast.validate import parse_date


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    order = sub.add_parser("cross-hire", help="kit hired in from other firms").add_subparsers(
        dest="subcommand", required=True
    )
    create = order.add_parser("create", help="order kit from another firm")
    create.add_argument("--supplier", required=True)
    create.add_argument("--supplier-reference")
    create.add_argument("--sku", required=True)
    create.add_argument("--quantity", type=int, required=True)
    create.add_argument("--weekly-rate", required=True, help="decimal amount per unit")
    create.add_argument("--from", dest="period_from", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--to", dest="period_to", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--hire-id", type=int)
    create.add_argument("--notes")
    show = order.add_parser("show", help="show a cross-hire order")
    show.add_argument("order_id", type=int)
    show.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    listing = order.add_parser("list", help="list cross-hire orders")
    listing.add_argument("--status", choices=list(CROSS_HIRE_STATUSES))
    listing.add_argument("--sku")
    listing.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    receive = order.add_parser("receive", help="record borrowed kit arriving")
    receive.add_argument("order_id", type=int)
    receive.add_argument("--quantity", type=int, required=True)
    receive.add_argument("--received", required=True, help="ISO YYYY-MM-DD")
    returning = order.add_parser("return", help="return borrowed kit to its owner")
    returning.add_argument("order_id", type=int)
    returning.add_argument("--quantity", type=int, required=True)
    returning.add_argument("--written-off", type=int, default=0)
    returning.add_argument("--returned", required=True, help="ISO YYYY-MM-DD")
    extend = order.add_parser("extend", help="extend the period with the owning firm")
    extend.add_argument("order_id", type=int)
    extend.add_argument("--to", dest="period_to", required=True, help="ISO YYYY-MM-DD")
    extend.add_argument("--reason", required=True)
    cancel = order.add_parser("cancel", help="cancel an order with nothing on hand")
    cancel.add_argument("order_id", type=int)
    cancel.add_argument("--reason", required=True)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    margin = report.add_parser("cross-hire-margin", help="borrowed cost vs hire revenue")
    margin.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    overdue = report.add_parser("cross-hire-overdue", help="borrowed kit past return date")
    overdue.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    exposure = report.add_parser("cross-hire-exposure", help="what is owed to lending firms")
    exposure.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("cross-hire", "create"): lambda db, args, actor: create_cross_hire(
        db,
        actor=actor(args),
        supplier_name=args.supplier,
        supplier_reference=args.supplier_reference,
        sku=args.sku,
        quantity=args.quantity,
        weekly_rate_cents=parse_money(args.weekly_rate, field="weekly rate"),
        period_from=parse_date(args.period_from, field="period from"),
        period_to=parse_date(args.period_to, field="period to"),
        hire_id=args.hire_id,
        notes=args.notes,
    ),
    ("cross-hire", "show"): lambda db, args, actor: get_cross_hire(
        db, args.order_id, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("cross-hire", "list"): lambda db, args, actor: list_cross_hire(
        db, status=args.status, sku=args.sku, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("cross-hire", "receive"): lambda db, args, actor: receive_cross_hire(
        db,
        actor=actor(args),
        order_id=args.order_id,
        quantity=args.quantity,
        received_on=parse_date(args.received, field="received date"),
    ),
    ("cross-hire", "return"): lambda db, args, actor: return_cross_hire(
        db,
        actor=actor(args),
        order_id=args.order_id,
        quantity=args.quantity,
        written_off_quantity=args.written_off,
        returned_on=parse_date(args.returned, field="returned date"),
    ),
    ("cross-hire", "extend"): lambda db, args, actor: extend_cross_hire(
        db,
        actor=actor(args),
        order_id=args.order_id,
        new_period_to=parse_date(args.period_to, field="period to"),
        reason=args.reason,
    ),
    ("cross-hire", "cancel"): lambda db, args, actor: cancel_cross_hire(
        db, actor=actor(args), order_id=args.order_id, reason=args.reason
    ),
    ("report", "cross-hire-margin"): lambda db, args, actor: cross_hire_margin_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "cross-hire-overdue"): lambda db, args, actor: cross_hire_overdue_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "cross-hire-exposure"): lambda db, args, actor: cross_hire_exposure_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
}

dispatch = make_dispatch(_HANDLERS)
