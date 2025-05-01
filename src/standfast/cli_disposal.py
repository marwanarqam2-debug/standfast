"""CLI commands for disposal lots."""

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
from standfast.disposal import (
    LOT_STATUSES,
    add_asset_item,
    add_component_item,
    cancel_lot,
    create_lot,
    get_lot,
    list_lots,
    open_lot,
    record_bid,
    remove_item,
    withdraw_bid,
)
from standfast.disposal_award import (
    award_lot,
    close_unsold,
    disposal_ageing,
    disposal_report,
    relist_lot,
    settle_lot,
)

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "create a draft disposal lot",
        (
            text_arg("--title", required=True),
            ("--reserve", {"default": "0", "help": "decimal reserve price"}),
            text_arg("--notes"),
        ),
    ),
    ("list", "list disposal lots", (("--status", {"choices": list(LOT_STATUSES)}),)),
    ("show", "show a lot with items and bids", (id_arg("lot_id"),)),
    (
        "add-asset",
        "add an in-service asset to a draft lot",
        (id_arg("lot_id"), int_arg("--asset-id", required=True)),
    ),
    (
        "add-component",
        "add a component quantity at a stated book value",
        (
            id_arg("lot_id"),
            int_arg("--component-id", required=True),
            int_arg("--quantity", required=True),
            ("--book-value", {"default": "0", "help": "decimal book value"}),
        ),
    ),
    (
        "remove-item",
        "remove an item from a draft lot",
        (id_arg("lot_id"), int_arg("--item-id", required=True)),
    ),
    (
        "open",
        "open a lot for bids",
        (
            id_arg("lot_id"),
            ("--opens-on", {"required": True, "help": "ISO date"}),
            ("--closes-on", {"required": True, "help": "ISO date"}),
        ),
    ),
    ("cancel", "cancel a draft or open lot", (id_arg("lot_id"), reason_arg())),
    (
        "bid",
        "record a bid (must beat the current highest)",
        (
            id_arg("lot_id"),
            text_arg("--bidder-name", required=True),
            ("--amount", {"required": True, "help": "decimal amount"}),
            ("--bid-on", {"required": True, "help": "ISO date"}),
            text_arg("--bidder-email"),
        ),
    ),
    ("withdraw-bid", "withdraw an active bid", (id_arg("bid_id"), reason_arg())),
    (
        "award",
        "award to the highest bid (not the lot creator)",
        (id_arg("lot_id"), ("--awarded-on", {"required": True, "help": "ISO date"})),
    ),
    (
        "settle",
        "record settlement money received",
        (
            id_arg("lot_id"),
            ("--settled-on", {"required": True, "help": "ISO date"}),
            text_arg("--payment-reference", required=True),
        ),
    ),
    (
        "close-unsold",
        "close unsold; items return untouched",
        (id_arg("lot_id"), ("--closed-on", {"required": True, "help": "ISO date"})),
    ),
    (
        "relist",
        "clone an unsold/cancelled lot into a fresh draft",
        (id_arg("lot_id"), ("--reserve", {"help": "decimal reserve price"})),
    ),
    ("report", "proceeds and gain/loss by status", (int_arg("--year"),)),
    (
        "ageing",
        "open lots past close and awarded lots awaiting settlement",
        (("--as-of", {"help": "ISO date (default: today)"}),),
    ),
)

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("disposal", "create"): bind(
        create_lot, money=("reserve_cents",), rename={"reserve_cents": "reserve"}
    ),
    ("disposal", "list"): bind(list_lots),
    ("disposal", "show"): bind(get_lot),
    ("disposal", "add-asset"): bind(add_asset_item),
    ("disposal", "add-component"): bind(
        add_component_item,
        money=("book_value_cents",),
        rename={"book_value_cents": "book_value"},
    ),
    ("disposal", "remove-item"): bind(remove_item),
    ("disposal", "open"): bind(open_lot, required_dates=("opens_on", "closes_on")),
    ("disposal", "cancel"): bind(cancel_lot),
    ("disposal", "bid"): bind(
        record_bid,
        required_dates=("bid_on",),
        money=("amount_cents",),
        rename={"amount_cents": "amount"},
    ),
    ("disposal", "withdraw-bid"): bind(withdraw_bid),
    ("disposal", "award"): bind(award_lot, required_dates=("awarded_on",)),
    ("disposal", "settle"): bind(settle_lot, required_dates=("settled_on",)),
    ("disposal", "close-unsold"): bind(close_unsold, required_dates=("closed_on",)),
    ("disposal", "relist"): bind(
        relist_lot, optional_money_params=("reserve_cents",), rename={"reserve_cents": "reserve"}
    ),
    ("disposal", "report"): bind(disposal_report),
    ("disposal", "ageing"): bind(disposal_ageing, today_dates=("as_of",)),
}

register, register_reports, dispatch = cli_module(
    groups=(("disposal", "asset disposal lots", _COMMANDS),),
    reports=None,
    handlers=_HANDLERS,
)
