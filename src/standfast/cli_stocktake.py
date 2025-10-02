"""CLI commands for stocktakes.

The counter is the ``--actor`` on ``count``/``recount`` and the
approver is the ``--actor`` on ``approve``; the service refuses an
approver who counted or submitted, so the two steps are naturally
run by different people with different actor names.
"""

from __future__ import annotations

from typing import Any

from standfast.cli_args import CommandSpec, Handler, bind, cli_module, id_arg, int_arg, text_arg
from standfast.money import parse_money
from standfast.stocktake import (
    STOCKTAKE_STATUSES,
    count_sheet,
    create_stocktake,
    get_stocktake,
    list_stocktakes,
    record_count,
)
from standfast.stocktake_approval import approve_stocktake, variance_report
from standfast.stocktake_lifecycle import (
    cancel_stocktake,
    pending_recounts,
    record_recount,
    submit_stocktake,
)
from standfast.yard_stock import CONDITION_POOLS

_ID = id_arg("stocktake_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "open a stocktake (one location, one yard, or every yard)",
        (
            int_arg("--yard-id"),
            int_arg("--location-id"),
            ("--blind", {"action": "store_true", "help": "hide expected quantities"}),
            int_arg("--recount-threshold-units", default=10),
            ("--recount-threshold-value", {"help": "variance value, e.g. 250.00"}),
            text_arg("--notes"),
        ),
    ),
    ("list", "list stocktakes", (("--status", {"choices": list(STOCKTAKE_STATUSES)}),)),
    ("show", "one stocktake with lines and variances", (_ID,)),
    ("sheet", "the count sheet (blind counts hide expected)", (_ID,)),
    (
        "count",
        "record a counted quantity (actor = counter)",
        (
            _ID,
            text_arg("--sku", required=True),
            int_arg("--location-id", required=True),
            int_arg("--quantity", required=True),
            ("--pool", {"choices": list(CONDITION_POOLS), "default": "serviceable"}),
        ),
    ),
    ("submit", "submit for review; large variances flag for recount", (_ID,)),
    ("recounts", "lines awaiting a recount", (_ID,)),
    (
        "recount",
        "recount one flagged line (second counter)",
        (_ID, id_arg("line_id"), int_arg("--quantity", required=True)),
    ),
    ("variance", "variance report valued at replacement cost", (_ID,)),
    ("approve", "approve and apply adjustments (approver must not have counted)", (_ID,)),
    (
        "cancel",
        "cancel a live stocktake with a reason",
        (_ID, text_arg("--reason", required=True)),
    ),
)


def _threshold_cents(_db: Any, args: Any) -> int:
    if args.recount_threshold_value is None:
        return 0
    return parse_money(args.recount_threshold_value, field="recount threshold value")


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("stocktake", "create"): bind(
        create_stocktake,
        rename={"blind_count": "blind"},
        db_transforms={"recount_threshold_value_cents": _threshold_cents},
    ),
    ("stocktake", "list"): bind(list_stocktakes),
    ("stocktake", "show"): bind(get_stocktake),
    ("stocktake", "sheet"): bind(count_sheet),
    ("stocktake", "count"): bind(record_count),
    ("stocktake", "submit"): bind(submit_stocktake),
    ("stocktake", "recounts"): bind(pending_recounts),
    ("stocktake", "recount"): bind(record_recount),
    ("stocktake", "variance"): bind(variance_report),
    ("stocktake", "approve"): bind(approve_stocktake),
    ("stocktake", "cancel"): bind(cancel_stocktake),
}

register, register_reports, dispatch = cli_module(
    groups=(("stocktake", "count yard stock against the system", _COMMANDS),),
    reports=(),
    handlers=_HANDLERS,
)
