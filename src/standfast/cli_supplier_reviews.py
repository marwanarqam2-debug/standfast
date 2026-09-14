"""CLI commands for supplier scorecards and review cases."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
)
from standfast.supplier_performance import (
    REVIEW_DECISIONS,
    REVIEW_STATUSES,
    cancel_supplier_review,
    decide_supplier_review,
    get_supplier_review,
    list_supplier_reviews,
    open_supplier_review,
    supplier_ranking,
    supplier_review_ageing,
    supplier_review_summary,
    supplier_scorecard,
)

_DATE = {"help": "ISO date YYYY-MM-DD"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "scorecard",
        "one supplier's exact performance scorecard",
        (id_arg("supplier_id"),),
    ),
    (
        "ranking",
        "suppliers ranked by derived score, unscored last",
        (("--include-inactive", {"action": "store_true"}),),
    ),
    (
        "open",
        "open a review case, snapshotting the derived score",
        (int_arg("--supplier-id", required=True), ("--opened-on", _DATE), ("--notes", {})),
    ),
    (
        "list",
        "list supplier review cases",
        ((("--status", {"choices": list(REVIEW_STATUSES)})), int_arg("--supplier-id")),
    ),
    ("show", "show one review case with today's scorecard", (id_arg("case_id"),)),
    (
        "decide",
        "decide a review (segregated from the opener)",
        (
            id_arg("case_id"),
            ("--decision", {"required": True, "choices": list(REVIEW_DECISIONS)}),
            reason_arg(),
            ("--decided-on", _DATE),
        ),
    ),
    (
        "cancel",
        "cancel an open review with a reason",
        (id_arg("case_id"), reason_arg()),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("supplier-ranking", "suppliers ranked by derived score", ()),
    ("supplier-reviews", "review counts and open cases", ()),
    ("supplier-review-ageing", "open reviews by age bucket", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("supplier-review", "scorecard"): bind(supplier_scorecard),
    ("supplier-review", "ranking"): bind(supplier_ranking),
    ("supplier-review", "open"): bind(open_supplier_review, today_dates=("opened_on",)),
    ("supplier-review", "list"): bind(list_supplier_reviews),
    ("supplier-review", "show"): bind(get_supplier_review),
    ("supplier-review", "decide"): bind(decide_supplier_review, today_dates=("decided_on",)),
    ("supplier-review", "cancel"): bind(cancel_supplier_review),
    ("report", "supplier-ranking"): bind(supplier_ranking),
    ("report", "supplier-reviews"): bind(supplier_review_summary),
    ("report", "supplier-review-ageing"): bind(supplier_review_ageing, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("supplier-review", "supplier scorecards and reviews", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
