"""CLI commands for tenders, bid/no-bid checklist and pipeline reports."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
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

_TENDER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "record a bid opportunity",
        (
            int_arg("--customer-id", required=True),
            text_arg("--title", required=True),
            ("--deadline", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--estimated-value", {"default": "0", "help": "decimal amount"}),
            int_arg("--win-probability-bp", default=0),
            int_arg("--site-id"),
            ("--description", {}),
            ("--notes", {}),
        ),
    ),
    ("show", "show a tender with checklist and assessment", (id_arg("tender_id"),)),
    (
        "list",
        "list tenders by deadline",
        (("--status", {"choices": list(TENDER_STATUSES)}), int_arg("--customer-id")),
    ),
    (
        "revise",
        "revise value/probability/deadline while live",
        (
            id_arg("tender_id"),
            ("--estimated-value", {"help": "decimal amount"}),
            int_arg("--win-probability-bp"),
            ("--deadline", {"help": "ISO YYYY-MM-DD"}),
        ),
    ),
    (
        "checklist-add",
        "add a bid/no-bid criterion",
        (
            id_arg("tender_id"),
            text_arg("--criterion", required=True),
            ("--weight", {"type": int, "required": True, "help": "1 to 10"}),
        ),
    ),
    (
        "checklist-defaults",
        "install the standard bid/no-bid criteria (idempotent)",
        (id_arg("tender_id"),),
    ),
    (
        "checklist-score",
        "score a criterion 0 to 5",
        (
            id_arg("tender_id"),
            text_arg("--criterion", required=True),
            int_arg("--score", required=True),
            ("--notes", {}),
        ),
    ),
    (
        "submit",
        "mark submitted (not after the deadline)",
        (
            id_arg("tender_id"),
            ("--submitted-on", {"help": "ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "decide",
        "record won/lost (lost needs a reason)",
        (
            id_arg("tender_id"),
            ("--outcome", {"required": True, "choices": ["won", "lost"]}),
            ("--decided-on", {"help": "ISO YYYY-MM-DD (default: today)"}),
            ("--loss-reason", {}),
        ),
    ),
    ("withdraw", "withdraw a live tender", (id_arg("tender_id"),)),
    (
        "convert",
        "create the draft quote pricing this tender",
        (
            id_arg("tender_id"),
            ("--valid-until", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--hire-start", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--hire-end", {"required": True, "help": "ISO YYYY-MM-DD"}),
            ("--deposit", {"default": "0", "help": "decimal amount"}),
            int_arg("--tax-rate-bp", default=0),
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
            int_arg("--within-days", default=14),
        ),
    ),
    ("tender-win-loss", "win rate, calibration and loss reasons", ()),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("tender", "create"): bind(
        create_tender,
        required_dates=("deadline_date",),
        money=("estimated_value_cents",),
        rename={"deadline_date": "deadline", "estimated_value_cents": "estimated_value"},
    ),
    ("tender", "show"): bind(get_tender),
    ("tender", "list"): bind(list_tenders),
    ("tender", "revise"): bind(
        revise_tender_estimate,
        dates=("deadline_date",),
        optional_money_params=("estimated_value_cents",),
        rename={"estimated_value_cents": "estimated_value", "deadline_date": "deadline"},
    ),
    ("tender", "checklist-add"): bind(add_checklist_item),
    ("tender", "checklist-defaults"): bind(install_default_checklist),
    ("tender", "checklist-score"): bind(score_checklist_item),
    ("tender", "submit"): bind(submit_tender, today_dates=("submitted_on",)),
    ("tender", "decide"): bind(decide_tender, today_dates=("decided_on",)),
    ("tender", "withdraw"): bind(withdraw_tender),
    ("tender", "convert"): bind(
        convert_tender_to_quote,
        required_dates=("valid_until", "hire_start_date", "hire_end_date"),
        money=("deposit_cents",),
        rename={
            "hire_start_date": "hire_start",
            "hire_end_date": "hire_end",
            "deposit_cents": "deposit",
            "tax_rate_basis_points": "tax_rate_bp",
        },
    ),
    ("report", "tender-pipeline"): bind(pipeline_report, today_dates=("as_of",)),
    ("report", "tender-deadlines"): bind(deadline_report, today_dates=("as_of",)),
    ("report", "tender-win-loss"): bind(win_loss_report),
}


register, register_reports, dispatch = cli_module(
    groups=(("tender", "tenders and bid/no-bid scoring", _TENDER_COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
