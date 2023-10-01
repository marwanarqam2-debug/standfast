"""CLI commands for tenders, bid/no-bid checklist and pipeline reports."""

from __future__ import annotations

import argparse

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
)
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

_TENDER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "record a bid opportunity",
        (
            ("--customer-id", {"type": int, "required": True}),
            ("--title", {"required": True}),
            ("--deadline", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--estimated-value", {"default": "0", "help": "decimal amount"}),
            ("--win-probability-bp", {"type": int, "default": 0}),
            ("--site-id", {"type": int}),
            ("--description", {}),
            ("--notes", {}),
        ),
    ),
    ("show", "show a tender with checklist and assessment", (("tender_id", {"type": int}),)),
    (
        "list",
        "list tenders by deadline",
        (("--status", {"choices": list(TENDER_STATUSES)}), ("--customer-id", {"type": int})),
    ),
    (
        "revise",
        "revise value/probability/deadline while live",
        (
            ("tender_id", {"type": int}),
            ("--estimated-value", {"help": "decimal amount"}),
            ("--win-probability-bp", {"type": int}),
            ("--deadline", {"help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "checklist-add",
        "add a bid/no-bid criterion",
        (
            ("tender_id", {"type": int}),
            ("--criterion", {"required": True}),
            ("--weight", {"type": int, "required": True, "help": "1 to 10"}),
        ),
    ),
    (
        "checklist-defaults",
        "install the standard bid/no-bid criteria (idempotent)",
        (("tender_id", {"type": int}),),
    ),
    (
        "checklist-score",
        "score a criterion 0 to 5",
        (
            ("tender_id", {"type": int}),
            ("--criterion", {"required": True}),
            ("--score", {"type": int, "required": True}),
            ("--notes", {}),
        ),
    ),
    (
        "submit",
        "mark submitted (not after the deadline)",
        (
            ("tender_id", {"type": int}),
            ("--submitted-on", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "decide",
        "record won/lost (lost needs a reason)",
        (
            ("tender_id", {"type": int}),
            ("--outcome", {"required": True, "choices": ["won", "lost"]}),
            ("--decided-on", {"help": "ISO YYYY-MM-DD (default: today)"}),
            ("--loss-reason", {}),
        ),
    ),
    ("withdraw", "withdraw a live tender", (("tender_id", {"type": int}),)),
    (
        "convert",
        "create the draft quote pricing this tender",
        (
            ("tender_id", {"type": int}),
            ("--valid-until", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--hire-start", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--hire-end", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--deposit", {"default": "0", "help": "decimal amount"}),
            ("--tax-rate-bp", {"type": int, "default": 0}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "tender-pipeline",
        "open tenders, gross and probability-weighted",
        (("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),),
    ),
    (
        "tender-deadlines",
        "open tenders due soon or overdue",
        (
            ("--as-of", {"help": "ISO YYYY-MM-DD (default: today)"}),
            ("--within-days", {"type": int, "default": 14}),
        ),
    ),
    ("tender-win-loss", "win rate, calibration and loss reasons", ()),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "tender", "tenders and bid/no-bid scoring", _TENDER_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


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
