"""CLI commands for workshop repair orders and their reports.

All rules live in the domain services; this module only parses
arguments -- decimal money and ISO dates at the edge -- and passes
them through.
"""

from __future__ import annotations

from standfast.analytics.workshop import (
    repair_queue,
    repair_vs_replacement,
    turnaround_report,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)
from standfast.workshop import (
    await_parts,
    cancel_repair_order,
    get_repair_order,
    list_repair_orders,
    raise_repair_order,
    reprioritise_repair_order,
    resume_repair_order,
    start_repair_order,
)
from standfast.workshop_completion import complete_repair_order, scrap_repair_order
from standfast.workshop_costing import add_repair_part, log_labour, remove_repair_part

_REPAIR_ORDER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "raise",
        "raise a repair order from the damaged pool",
        (
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
            ("--fault", {"required": True, "help": "what is wrong with the units"}),
            ("--source", {"default": "stock", "choices": ["hire", "inspection", "stock"]}),
            int_arg("--hire-id"),
            int_arg("--inspection-id"),
            ("--priority", {"default": "normal", "choices": ["low", "normal", "high", "urgent"]}),
            ("--labour-rate", {"default": "0", "help": "decimal amount per labour hour"}),
            ("--from-location-id", {"type": int, "help": "quarantine location the units sit in"}),
            ("--date", {"help": "raised date, ISO YYYY-MM-DD (default: today)"}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list repair orders",
        (
            (
                "--status",
                {
                    "choices": [
                        "queued",
                        "in_progress",
                        "awaiting_parts",
                        "completed",
                        "scrapped",
                        "cancelled",
                    ]
                },
            ),
            ("--sku", {}),
        ),
    ),
    ("show", "show one repair order with its parts", (id_arg("repair_order_id"),)),
    (
        "start",
        "start work on a queued order",
        (id_arg("repair_order_id"), ("--date", {"help": "started date (default: today)"})),
    ),
    ("await-parts", "park an order while parts are sourced", (id_arg("repair_order_id"),)),
    ("resume", "resume an order awaiting parts", (id_arg("repair_order_id"),)),
    (
        "reprioritise",
        "change an open order's priority",
        (
            id_arg("repair_order_id"),
            ("priority", {"choices": ["low", "normal", "high", "urgent"]}),
        ),
    ),
    (
        "cancel",
        "cancel an open order",
        (id_arg("repair_order_id"), reason_arg()),
    ),
    (
        "add-part",
        "consume serviceable stock as a part",
        (
            id_arg("repair_order_id"),
            text_arg("--sku", required=True),
            int_arg("--quantity", required=True),
            ("--unit-cost", {"help": "decimal; default is replacement cost"}),
        ),
    ),
    (
        "remove-part",
        "return an unused part to stock",
        (id_arg("repair_order_id"), text_arg("--sku", required=True)),
    ),
    (
        "labour",
        "log labour minutes on an order",
        (
            id_arg("repair_order_id"),
            int_arg("--minutes", required=True),
            ("--labour-rate", {"help": "decimal per hour; reprices all minutes"}),
        ),
    ),
    (
        "complete",
        "complete an order as repaired",
        (
            id_arg("repair_order_id"),
            ("--date", {"help": "completed date (default: today)"}),
            int_arg("--labour-minutes", default=0),
            ("--to-location-id", {"type": int, "help": "shelve repaired units serviceable here"}),
        ),
    ),
    (
        "scrap",
        "scrap the units and write them off",
        (
            id_arg("repair_order_id"),
            reason_arg(),
            ("--date", {"help": "scrapped date (default: today)"}),
            int_arg("--labour-minutes", default=0),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "repair-queue",
        "open repair orders by priority and age",
        (as_of_arg(),),
    ),
    (
        "repair-turnaround",
        "raised-to-completed days for finished repairs",
        (
            ("--from", {"dest": "date_from", "help": "completed on/after this date"}),
            ("--to", {"dest": "date_to", "help": "completed on/before this date"}),
        ),
    ),
    (
        "repair-vs-replacement",
        "repair cost against replacement cost",
        (
            ("--only-exceeds", {"action": "store_true", "help": "only orders at/over replacement"}),
            ("--finished-only", {"action": "store_true", "help": "exclude open orders"}),
        ),
    ),
)


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("repair-order", "raise"): bind(
        raise_repair_order,
        dates=("raised_on",),
        money=("labour_rate_cents_per_hour",),
        rename={
            "fault_description": "fault",
            "source_hire_id": "hire_id",
            "source_inspection_id": "inspection_id",
            "labour_rate_cents_per_hour": "labour_rate",
            "raised_on": "date",
        },
    ),
    ("repair-order", "list"): bind(list_repair_orders),
    ("repair-order", "show"): bind(get_repair_order),
    ("repair-order", "start"): bind(
        start_repair_order, dates=("started_on",), rename={"started_on": "date"}
    ),
    ("repair-order", "await-parts"): bind(await_parts),
    ("repair-order", "resume"): bind(resume_repair_order),
    ("repair-order", "reprioritise"): bind(reprioritise_repair_order),
    ("repair-order", "cancel"): bind(cancel_repair_order),
    ("repair-order", "add-part"): bind(
        add_repair_part,
        optional_money_params=("unit_cost_cents",),
        rename={"unit_cost_cents": "unit_cost"},
    ),
    ("repair-order", "remove-part"): bind(remove_repair_part),
    ("repair-order", "labour"): bind(
        log_labour,
        optional_money_params=("rate_cents_per_hour",),
        rename={"rate_cents_per_hour": "labour_rate"},
    ),
    ("repair-order", "complete"): bind(
        complete_repair_order, dates=("completed_on",), rename={"completed_on": "date"}
    ),
    ("repair-order", "scrap"): bind(
        scrap_repair_order, dates=("completed_on",), rename={"completed_on": "date"}
    ),
    ("report", "repair-queue"): bind(repair_queue, dates=("as_of",)),
    ("report", "repair-turnaround"): bind(turnaround_report, dates=("date_from", "date_to")),
    ("report", "repair-vs-replacement"): lambda db, args, actor: repair_vs_replacement(
        db,
        only_exceeds=args.only_exceeds,
        include_open=not args.finished_only,
    ),
}


register, register_reports, dispatch = cli_module(
    groups=(("repair-order", "workshop repair orders", _REPAIR_ORDER_COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
