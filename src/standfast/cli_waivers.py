"""CLI commands for damage waivers."""

from __future__ import annotations

from standfast.cli_args import (
    CommandSpec,
    Handler,
    bind,
    cli_module,
    id_arg,
    int_arg,
    reason_arg,
    text_arg,
)
from standfast.waiver_claims import record_claim, waiver_exposure_report, waiver_income_report
from standfast.waivers import (
    PRODUCT_STATUSES,
    WAIVER_STATUSES,
    archive_product,
    attach_waiver,
    cancel_waiver,
    create_product,
    get_waiver,
    list_products,
    list_waivers,
)

_DATE = {"required": True, "help": "ISO date"}
_MONEY = {"help": "amount, e.g. 100.00"}

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "product-create",
        "create a waiver product (rate in bp of hire value)",
        (
            text_arg("--code", required=True),
            text_arg("--name", required=True),
            int_arg("--rate-bp", required=True),
            ("--excess", {**_MONEY, "default": "0"}),
            ("--cap", _MONEY),
            ("--aggregate-cap", _MONEY),
            text_arg("--notes"),
        ),
    ),
    (
        "product-list",
        "list waiver products",
        (("--status", {"choices": list(PRODUCT_STATUSES)}),),
    ),
    ("product-archive", "archive a waiver product", (id_arg("product_id"),)),
    (
        "attach",
        "attach waiver cover to a hire (terms snapshot)",
        (
            int_arg("--hire-id", required=True),
            int_arg("--product-id", required=True),
            ("--attached-on", _DATE),
        ),
    ),
    (
        "list",
        "list hire waivers",
        (("--status", {"choices": list(WAIVER_STATUSES)}), int_arg("--hire-id")),
    ),
    ("show", "show one waiver with claims and remaining cover", (id_arg("waiver_id"),)),
    (
        "claim",
        "record a damage claim (excess, offset, customer pays)",
        (
            id_arg("waiver_id"),
            ("--claim-on", _DATE),
            ("--damage", {**_MONEY, "required": True}),
            text_arg("--description", required=True),
        ),
    ),
    (
        "cancel",
        "cancel cover with no claims",
        (id_arg("waiver_id"), ("--cancelled-on", _DATE), reason_arg()),
    ),
    ("exposure", "remaining aggregate cover by customer", ()),
    (
        "income",
        "waiver premiums, offsets and net by product",
        (
            ("--date-from", {"help": "ISO date"}),
            ("--date-to", {"help": "ISO date"}),
        ),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("waiver", "product-create"): bind(
        create_product,
        money=("excess_cents",),
        optional_money_params=("cap_cents", "aggregate_cap_cents"),
        rename={
            "excess_cents": "excess",
            "cap_cents": "cap",
            "aggregate_cap_cents": "aggregate_cap",
        },
    ),
    ("waiver", "product-list"): bind(list_products),
    ("waiver", "product-archive"): bind(archive_product),
    ("waiver", "attach"): bind(attach_waiver, required_dates=("attached_on",)),
    ("waiver", "list"): bind(list_waivers),
    ("waiver", "show"): bind(get_waiver),
    ("waiver", "claim"): bind(
        record_claim,
        required_dates=("claim_on",),
        money=("damage_cents",),
        rename={"damage_cents": "damage"},
    ),
    ("waiver", "cancel"): bind(cancel_waiver, required_dates=("cancelled_on",)),
    ("waiver", "exposure"): bind(waiver_exposure_report),
    ("waiver", "income"): bind(waiver_income_report, dates=("date_from", "date_to")),
    ("report", "waiver-exposure"): bind(waiver_exposure_report),
    ("report", "waiver-income"): bind(waiver_income_report, dates=("date_from", "date_to")),
}

_REPORTS: tuple[CommandSpec, ...] = (
    ("waiver-exposure", "remaining aggregate waiver cover by customer", ()),
    (
        "waiver-income",
        "waiver premiums, offsets and net by product",
        (("--date-from", {"help": "ISO date"}), ("--date-to", {"help": "ISO date"})),
    ),
)

register, register_reports, dispatch = cli_module(
    groups=(("waiver", "damage waiver products, cover and claims", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
