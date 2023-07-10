"""CLI commands for tenders, bid/no-bid checklist and pipeline reports."""

from __future__ import annotations

import argparse

from standfast.cli_args import Handler, date_or_today, make_dispatch
from standfast.money import parse_money
from standfast.tender_conversion import convert_tender_to_quote
from standfast.tender_reports import deadline_report, pipeline_report, win_loss_report
from standfast.tenders import (
    TENDER_STATUSES,
    add_checklist_item,
    create_tender,
    decide_tender,
    get_tender,
    install_default_checklist,
    list_tenders,
    revise_tender_estimate,
    score_checklist_item,
    submit_tender,
    withdraw_tender,
)
from standfast.validate import parse_date


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    tender = sub.add_parser("tender", help="tenders and bid/no-bid scoring").add_subparsers(
        dest="subcommand", required=True
    )
    create = tender.add_parser("create", help="record a bid opportunity")
    create.add_argument("--customer-id", type=int, required=True)
    create.add_argument("--title", required=True)
    create.add_argument("--deadline", required=True, help="ISO YYYY-MM-DD")
    create.add_argument("--estimated-value", default="0", help="decimal amount")
    create.add_argument("--win-probability-bp", type=int, default=0)
    create.add_argument("--site-id", type=int)
    create.add_argument("--description")
    create.add_argument("--notes")
    show = tender.add_parser("show", help="show a tender with checklist and assessment")
    show.add_argument("tender_id", type=int)
    listing = tender.add_parser("list", help="list tenders by deadline")
    listing.add_argument("--status", choices=list(TENDER_STATUSES))
    listing.add_argument("--customer-id", type=int)
    revise = tender.add_parser("revise", help="revise value/probability/deadline while live")
    revise.add_argument("tender_id", type=int)
    revise.add_argument("--estimated-value", help="decimal amount")
    revise.add_argument("--win-probability-bp", type=int)
    revise.add_argument("--deadline", help="ISO YYYY-MM-DD")
    checklist = tender.add_parser("checklist-add", help="add a bid/no-bid criterion")
    checklist.add_argument("tender_id", type=int)
    checklist.add_argument("--criterion", required=True)
    checklist.add_argument("--weight", type=int, required=True, help="1 to 10")
    defaults = tender.add_parser(
        "checklist-defaults", help="install the standard bid/no-bid criteria (idempotent)"
    )
    defaults.add_argument("tender_id", type=int)
    score = tender.add_parser("checklist-score", help="score a criterion 0 to 5")
    score.add_argument("tender_id", type=int)
    score.add_argument("--criterion", required=True)
    score.add_argument("--score", type=int, required=True)
    score.add_argument("--notes")
    submit = tender.add_parser("submit", help="mark submitted (not after the deadline)")
    submit.add_argument("tender_id", type=int)
    submit.add_argument("--submitted-on", help="ISO YYYY-MM-DD (default: today)")
    decide = tender.add_parser("decide", help="record won/lost (lost needs a reason)")
    decide.add_argument("tender_id", type=int)
    decide.add_argument("--outcome", required=True, choices=["won", "lost"])
    decide.add_argument("--decided-on", help="ISO YYYY-MM-DD (default: today)")
    decide.add_argument("--loss-reason")
    withdraw = tender.add_parser("withdraw", help="withdraw a live tender")
    withdraw.add_argument("tender_id", type=int)
    convert = tender.add_parser("convert", help="create the draft quote pricing this tender")
    convert.add_argument("tender_id", type=int)
    convert.add_argument("--valid-until", required=True, help="ISO YYYY-MM-DD")
    convert.add_argument("--hire-start", required=True, help="ISO YYYY-MM-DD")
    convert.add_argument("--hire-end", required=True, help="ISO YYYY-MM-DD")
    convert.add_argument("--deposit", default="0", help="decimal amount")
    convert.add_argument("--tax-rate-bp", type=int, default=0)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    pipeline = report.add_parser(
        "tender-pipeline", help="open tenders, gross and probability-weighted"
    )
    pipeline.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    deadlines = report.add_parser("tender-deadlines", help="open tenders due soon or overdue")
    deadlines.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    deadlines.add_argument("--within-days", type=int, default=14)
    report.add_parser("tender-win-loss", help="win rate, calibration and loss reasons")


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("tender", "create"): lambda db, args, actor: create_tender(
        db,
        actor=actor(args),
        customer_id=args.customer_id,
        title=args.title,
        deadline_date=parse_date(args.deadline, field="deadline"),
        estimated_value_cents=parse_money(args.estimated_value, field="estimated value"),
        win_probability_bp=args.win_probability_bp,
        site_id=args.site_id,
        description=args.description,
        notes=args.notes,
    ),
    ("tender", "show"): lambda db, args, actor: get_tender(db, args.tender_id),
    ("tender", "list"): lambda db, args, actor: list_tenders(
        db, status=args.status, customer_id=args.customer_id
    ),
    ("tender", "revise"): lambda db, args, actor: revise_tender_estimate(
        db,
        actor=actor(args),
        tender_id=args.tender_id,
        estimated_value_cents=(
            None
            if args.estimated_value is None
            else parse_money(args.estimated_value, field="estimated value")
        ),
        win_probability_bp=args.win_probability_bp,
        deadline_date=(
            None if args.deadline is None else parse_date(args.deadline, field="deadline")
        ),
    ),
    ("tender", "checklist-add"): lambda db, args, actor: add_checklist_item(
        db,
        actor=actor(args),
        tender_id=args.tender_id,
        criterion=args.criterion,
        weight=args.weight,
    ),
    ("tender", "checklist-defaults"): lambda db, args, actor: install_default_checklist(
        db, actor=actor(args), tender_id=args.tender_id
    ),
    ("tender", "checklist-score"): lambda db, args, actor: score_checklist_item(
        db,
        actor=actor(args),
        tender_id=args.tender_id,
        criterion=args.criterion,
        score=args.score,
        notes=args.notes,
    ),
    ("tender", "submit"): lambda db, args, actor: submit_tender(
        db,
        actor=actor(args),
        tender_id=args.tender_id,
        submitted_on=date_or_today(args.submitted_on, "submitted-on"),
    ),
    ("tender", "decide"): lambda db, args, actor: decide_tender(
        db,
        actor=actor(args),
        tender_id=args.tender_id,
        outcome=args.outcome,
        decided_on=date_or_today(args.decided_on, "decided-on"),
        loss_reason=args.loss_reason,
    ),
    ("tender", "withdraw"): lambda db, args, actor: withdraw_tender(
        db, actor=actor(args), tender_id=args.tender_id
    ),
    ("tender", "convert"): lambda db, args, actor: convert_tender_to_quote(
        db,
        actor=actor(args),
        tender_id=args.tender_id,
        valid_until=parse_date(args.valid_until, field="valid until"),
        hire_start_date=parse_date(args.hire_start, field="hire start"),
        hire_end_date=parse_date(args.hire_end, field="hire end"),
        deposit_cents=parse_money(args.deposit, field="deposit"),
        tax_rate_basis_points=args.tax_rate_bp,
    ),
    ("report", "tender-pipeline"): lambda db, args, actor: pipeline_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "tender-deadlines"): lambda db, args, actor: deadline_report(
        db, as_of=date_or_today(args.as_of, "as-of"), within_days=args.within_days
    ),
    ("report", "tender-win-loss"): lambda db, args, actor: win_loss_report(db),
}

dispatch = make_dispatch(_HANDLERS)
