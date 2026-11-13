"""CLI commands for cross-hire orders."""

from __future__ import annotations

from standfast.cli_args import (
    REQUIRED_DATE_KWARGS,
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    text_arg,
)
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

_ID = id_arg("order_id")

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "order kit from another firm",
        (
            text_arg("--supplier", required=True),
            text_arg("--supplier-reference"),
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
            ("--weekly-rate", {"required": True, "help": "decimal amount per unit"}),
            ("--from", {"dest": "period_from", **REQUIRED_DATE_KWARGS}),
            ("--to", {"dest": "period_to", **REQUIRED_DATE_KWARGS}),
            int_arg("--hire-id"),
            text_arg("--notes"),
        ),
    ),
    ("show", "show a cross-hire order", (_ID, as_of_arg())),
    (
        "list",
        "list cross-hire orders",
        (("--status", {"choices": list(CROSS_HIRE_STATUSES)}), text_arg("--sku"), as_of_arg()),
    ),
    (
        "receive",
        "record borrowed kit arriving",
        (_ID, int_arg("--quantity", required=True), ("--received", REQUIRED_DATE_KWARGS)),
    ),
    (
        "return",
        "return borrowed kit to its owner",
        (
            _ID,
            int_arg("--quantity", required=True),
            int_arg("--written-off", default=0),
            ("--returned", REQUIRED_DATE_KWARGS),
        ),
    ),
    (
        "extend",
        "extend the period with the owning firm",
        (
            _ID,
            ("--to", {"dest": "period_to", **REQUIRED_DATE_KWARGS}),
            text_arg("--reason", required=True),
        ),
    ),
    (
        "cancel",
        "cancel an order with nothing on hand",
        (_ID, text_arg("--reason", required=True)),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("cross-hire-margin", "borrowed cost vs hire revenue", (as_of_arg(),)),
    ("cross-hire-overdue", "borrowed kit past return date", (as_of_arg(),)),
    ("cross-hire-exposure", "what is owed to lending firms", (as_of_arg(),)),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("cross-hire", "create"): bind(
        create_cross_hire,
        required_dates=("period_from", "period_to"),
        rename={"supplier_name": "supplier", "weekly_rate_cents": "weekly_rate"},
    ),
    ("cross-hire", "show"): bind(get_cross_hire, today_dates=("as_of",)),
    ("cross-hire", "list"): bind(list_cross_hire, today_dates=("as_of",)),
    ("cross-hire", "receive"): bind(
        receive_cross_hire,
        required_dates=("received_on",),
        rename={"received_on": "received"},
    ),
    ("cross-hire", "return"): bind(
        return_cross_hire,
        required_dates=("returned_on",),
        rename={"returned_on": "returned", "written_off_quantity": "written_off"},
    ),
    ("cross-hire", "extend"): bind(
        extend_cross_hire,
        required_dates=("new_period_to",),
        rename={"new_period_to": "period_to"},
    ),
    ("cross-hire", "cancel"): bind(cancel_cross_hire),
    ("report", "cross-hire-margin"): bind(cross_hire_margin_report, today_dates=("as_of",)),
    ("report", "cross-hire-overdue"): bind(cross_hire_overdue_report, today_dates=("as_of",)),
    ("report", "cross-hire-exposure"): bind(cross_hire_exposure_report, today_dates=("as_of",)),
}
register, register_reports, dispatch = cli_module(
    groups=(("cross-hire", "kit hired in from other firms", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
