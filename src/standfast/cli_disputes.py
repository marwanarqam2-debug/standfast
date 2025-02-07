"""CLI commands for customer disputes."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
from standfast.disputes import (
    DISPUTE_STATUSES,
    EVIDENCE_KINDS,
    add_evidence,
    dispute_ageing,
    dispute_summary,
    get_dispute,
    list_disputes,
    open_dispute,
    reject_dispute,
    resolve_credit,
    resolve_writeoff,
    start_review,
    withdraw_dispute,
)

_RESOLVE_ARGS = (
    id_arg("dispute_id"),
    ("--resolved-on", {"required": True, "help": "ISO date"}),
    text_arg("--notes"),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "open",
        "open a dispute for an exact amount of an invoice or hire",
        (
            int_arg("--invoice-id"),
            int_arg("--hire-id"),
            int_arg("--amount-cents", required=True),
            text_arg("--reason", required=True),
            ("--opened-on", {"required": True, "help": "ISO date"}),
        ),
    ),
    (
        "list",
        "list disputes",
        (
            ("--status", {"choices": list(DISPUTE_STATUSES)}),
            int_arg("--customer-id"),
            int_arg("--invoice-id"),
        ),
    ),
    ("show", "show one dispute with evidence", (id_arg("dispute_id"),)),
    (
        "evidence",
        "append evidence to a live dispute",
        (
            id_arg("dispute_id"),
            ("--kind", {"choices": list(EVIDENCE_KINDS), "required": True}),
            text_arg("--body", required=True),
        ),
    ),
    ("review", "move an open dispute under review", (id_arg("dispute_id"),)),
    ("resolve-credit", "uphold: credit the disputed amount", _RESOLVE_ARGS),
    ("resolve-writeoff", "write the disputed amount off", _RESOLVE_ARGS),
    ("reject", "reject the dispute; balance stands", _RESOLVE_ARGS),
    ("withdraw", "opener withdraws the dispute", _RESOLVE_ARGS),
    ("ageing", "open disputes by age bucket", (as_of_arg(),)),
    ("summary", "resolution outcomes and open exposure", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("dispute", "open"): bind(open_dispute, required_dates=("opened_on",)),
    ("dispute", "list"): bind(list_disputes),
    ("dispute", "show"): bind(get_dispute),
    ("dispute", "evidence"): bind(add_evidence),
    ("dispute", "review"): bind(start_review),
    ("dispute", "resolve-credit"): bind(resolve_credit, required_dates=("resolved_on",)),
    ("dispute", "resolve-writeoff"): bind(resolve_writeoff, required_dates=("resolved_on",)),
    ("dispute", "reject"): bind(reject_dispute, required_dates=("resolved_on",)),
    ("dispute", "withdraw"): bind(withdraw_dispute, required_dates=("resolved_on",)),
    ("dispute", "ageing"): bind(dispute_ageing, today_dates=("as_of",)),
    ("dispute", "summary"): bind(dispute_summary, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("dispute", "customer disputes", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
