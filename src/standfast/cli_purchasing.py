"""CLI commands for suppliers, purchase orders and goods receipts.

All rules live in the domain services; this module only parses
arguments -- decimal money and ISO dates at the edge, ``SKU:QTY``
receipt lines -- and passes them through.
"""

from __future__ import annotations

import argparse

from standfast.analytics.purchasing import (
    purchase_order_ageing,
    reorder_suggestions,
    supplier_report,
)
from standfast.cli_args import Handler, make_dispatch, optional_date
from standfast.errors import ValidationError
from standfast.goods_receipts import (
    get_goods_receipt,
    list_goods_receipts,
    receive_purchase_order,
)
from standfast.money import parse_money
from standfast.purchasing import (
    add_purchase_order_line,
    cancel_purchase_order,
    create_purchase_order,
    get_purchase_order,
    list_purchase_orders,
    remove_purchase_order_line,
    send_purchase_order,
)
from standfast.settings import default_payment_terms_days, default_tax_rate_basis_points
from standfast.suppliers import (
    create_supplier,
    get_supplier,
    list_supplier_prices,
    list_suppliers,
    remove_supplier_price,
    set_supplier_price,
    set_supplier_status,
    update_supplier,
)


def _parse_receipt_lines(values: list[str]) -> list[tuple[str, int]]:
    lines: list[tuple[str, int]] = []
    for value in values:
        sku, sep, quantity = value.rpartition(":")
        if not sep or not sku.strip() or not quantity.strip():
            raise ValidationError(
                f"receipt line must be 'SKU:QTY': {value!r}",
                code="receipt_line_format_invalid",
            )
        try:
            parsed = int(quantity)
        except ValueError:
            raise ValidationError(
                f"receipt line quantity must be a whole number: {value!r}",
                code="receipt_line_format_invalid",
            ) from None
        lines.append((sku.strip(), parsed))
    return lines


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    supplier = sub.add_parser("supplier", help="manage suppliers").add_subparsers(
        dest="subcommand", required=True
    )
    add = supplier.add_parser("add", help="add a supplier")
    add.add_argument("--name", required=True)
    add.add_argument("--contact-name")
    add.add_argument("--email")
    add.add_argument("--phone")
    add.add_argument("--address")
    add.add_argument("--payment-terms-days", type=int, help="default: settings")
    add.add_argument("--notes")
    listing = supplier.add_parser("list", help="list suppliers")
    listing.add_argument("--status", choices=["active", "inactive"])
    show = supplier.add_parser("show", help="show a supplier with its price list")
    show.add_argument("supplier_id", type=int)
    update = supplier.add_parser("update", help="update supplier details")
    update.add_argument("supplier_id", type=int)
    update.add_argument("--name")
    update.add_argument("--contact-name")
    update.add_argument("--email")
    update.add_argument("--phone")
    update.add_argument("--address")
    update.add_argument("--payment-terms-days", type=int)
    update.add_argument("--notes")
    status = supplier.add_parser("status", help="activate or deactivate a supplier")
    status.add_argument("supplier_id", type=int)
    status.add_argument("status", choices=["active", "inactive"])
    price = supplier.add_parser("price", help="set a supplier price for a component")
    price.add_argument("supplier_id", type=int)
    price.add_argument("--sku", required=True)
    price.add_argument("--unit-price", required=True, help="decimal amount per unit")
    price.add_argument("--lead-days", type=int, default=0)
    price.add_argument("--minimum-order-quantity", type=int, default=1)
    price.add_argument("--supplier-sku")
    prices = supplier.add_parser("prices", help="list supplier prices, cheapest first")
    prices.add_argument("--supplier-id", type=int)
    prices.add_argument("--sku")
    prices.add_argument("--include-inactive", action="store_true")
    unprice = supplier.add_parser("unprice", help="withdraw a supplier price")
    unprice.add_argument("supplier_id", type=int)
    unprice.add_argument("--sku", required=True)

    order = sub.add_parser("purchase-order", help="buy replacement stock").add_subparsers(
        dest="subcommand", required=True
    )
    create = order.add_parser("create", help="draft a purchase order")
    create.add_argument("--supplier-id", type=int, required=True)
    create.add_argument(
        "--tax-rate-bp",
        type=int,
        help="tax rate bp, 2000 = 20%% (default: settings)",
    )
    create.add_argument("--notes")
    line = order.add_parser("add-line", help="add a component line to a draft order")
    line.add_argument("purchase_order_id", type=int)
    line.add_argument("--sku", required=True)
    line.add_argument("--quantity", type=int, required=True)
    line.add_argument("--unit-price", help="override the supplier price (decimal)")
    remove = order.add_parser("remove-line", help="remove a line from a draft order")
    remove.add_argument("purchase_order_id", type=int)
    remove.add_argument("--sku", required=True)
    show = order.add_parser("show", help="show an order with its lines")
    show.add_argument("purchase_order_id", type=int)
    listing = order.add_parser("list", help="list purchase orders")
    listing.add_argument(
        "--status",
        choices=["draft", "sent", "part_received", "received", "cancelled"],
    )
    listing.add_argument("--supplier-id", type=int)
    send = order.add_parser("send", help="send a draft order to its supplier")
    send.add_argument("purchase_order_id", type=int)
    send.add_argument("--date", help="sent date, ISO YYYY-MM-DD (default: today)")
    send.add_argument("--expected", help="expected date (default: sent + longest lead)")
    cancel = order.add_parser("cancel", help="cancel an order or its outstanding remainder")
    cancel.add_argument("purchase_order_id", type=int)
    cancel.add_argument("--reason", required=True)
    cancel.add_argument("--date", help="cancelled date, ISO YYYY-MM-DD (default: today)")
    receive = order.add_parser("receive", help="record goods arriving against an order")
    receive.add_argument("purchase_order_id", type=int)
    receive.add_argument("--line", action="append", required=True, help="SKU:QTY, repeatable")
    receive.add_argument("--date", help="received date, ISO YYYY-MM-DD (default: today)")
    receive.add_argument("--location-id", type=int, help="put received units away serviceable here")
    receive.add_argument("--notes")
    receipts = order.add_parser("receipts", help="goods receipts against an order")
    receipts.add_argument("purchase_order_id", type=int)

    receipt = sub.add_parser("goods-receipt", help="goods receipts").add_subparsers(
        dest="subcommand", required=True
    )
    show = receipt.add_parser("show", help="show one goods receipt")
    show.add_argument("receipt_id", type=int)
    listing = receipt.add_parser("list", help="list goods receipts")
    listing.add_argument("--purchase-order-id", type=int)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    report.add_parser("reorder", help="components below their reorder point")
    report.add_parser("suppliers", help="supplier spend and lead-time performance")
    ageing = report.add_parser(
        "purchase-order-ageing", help="open purchase orders by age and overdue bucket"
    )
    ageing.add_argument("--as-of", help="ISO date (default: today)")


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("supplier", "add"): lambda db, args, actor: create_supplier(
        db,
        actor=actor(args),
        name=args.name,
        contact_name=args.contact_name,
        email=args.email,
        phone=args.phone,
        address=args.address,
        payment_terms_days=(
            args.payment_terms_days
            if args.payment_terms_days is not None
            else default_payment_terms_days(db)
        ),
        notes=args.notes,
    ),
    ("supplier", "list"): lambda db, args, actor: list_suppliers(db, status=args.status),
    ("supplier", "show"): lambda db, args, actor: get_supplier(db, args.supplier_id),
    ("supplier", "update"): lambda db, args, actor: update_supplier(
        db,
        actor=actor(args),
        supplier_id=args.supplier_id,
        name=args.name,
        contact_name=args.contact_name,
        email=args.email,
        phone=args.phone,
        address=args.address,
        payment_terms_days=args.payment_terms_days,
        notes=args.notes,
    ),
    ("supplier", "status"): lambda db, args, actor: set_supplier_status(
        db, actor=actor(args), supplier_id=args.supplier_id, status=args.status
    ),
    ("supplier", "price"): lambda db, args, actor: set_supplier_price(
        db,
        actor=actor(args),
        supplier_id=args.supplier_id,
        sku=args.sku,
        unit_price_cents=parse_money(args.unit_price, field="unit price"),
        lead_days=args.lead_days,
        minimum_order_quantity=args.minimum_order_quantity,
        supplier_sku=args.supplier_sku,
    ),
    ("supplier", "prices"): lambda db, args, actor: list_supplier_prices(
        db,
        supplier_id=args.supplier_id,
        sku=args.sku,
        include_inactive=args.include_inactive,
    ),
    ("supplier", "unprice"): lambda db, args, actor: remove_supplier_price(
        db, actor=actor(args), supplier_id=args.supplier_id, sku=args.sku
    ),
    ("purchase-order", "create"): lambda db, args, actor: create_purchase_order(
        db,
        actor=actor(args),
        supplier_id=args.supplier_id,
        tax_rate_basis_points=(
            args.tax_rate_bp if args.tax_rate_bp is not None else default_tax_rate_basis_points(db)
        ),
        notes=args.notes,
    ),
    ("purchase-order", "add-line"): lambda db, args, actor: add_purchase_order_line(
        db,
        actor=actor(args),
        purchase_order_id=args.purchase_order_id,
        sku=args.sku,
        quantity=args.quantity,
        unit_price_cents=(
            parse_money(args.unit_price, field="unit price")
            if args.unit_price is not None
            else None
        ),
    ),
    ("purchase-order", "remove-line"): lambda db, args, actor: remove_purchase_order_line(
        db, actor=actor(args), purchase_order_id=args.purchase_order_id, sku=args.sku
    ),
    ("purchase-order", "show"): lambda db, args, actor: get_purchase_order(
        db, args.purchase_order_id
    ),
    ("purchase-order", "list"): lambda db, args, actor: list_purchase_orders(
        db, status=args.status, supplier_id=args.supplier_id
    ),
    ("purchase-order", "send"): lambda db, args, actor: send_purchase_order(
        db,
        actor=actor(args),
        purchase_order_id=args.purchase_order_id,
        sent_on=optional_date(args.date, "sent date"),
        expected_on=optional_date(args.expected, "expected date"),
    ),
    ("purchase-order", "cancel"): lambda db, args, actor: cancel_purchase_order(
        db,
        actor=actor(args),
        purchase_order_id=args.purchase_order_id,
        reason=args.reason,
        cancelled_on=optional_date(args.date, "cancelled date"),
    ),
    ("purchase-order", "receive"): lambda db, args, actor: receive_purchase_order(
        db,
        actor=actor(args),
        purchase_order_id=args.purchase_order_id,
        lines=_parse_receipt_lines(args.line),
        received_on=optional_date(args.date, "received date"),
        location_id=args.location_id,
        notes=args.notes,
    ),
    ("purchase-order", "receipts"): lambda db, args, actor: list_goods_receipts(
        db, purchase_order_id=args.purchase_order_id
    ),
    ("report", "reorder"): lambda db, args, actor: reorder_suggestions(db),
    ("report", "suppliers"): lambda db, args, actor: supplier_report(db),
    ("report", "purchase-order-ageing"): lambda db, args, actor: purchase_order_ageing(
        db, as_of=optional_date(args.as_of, "as-of date")
    ),
    ("goods-receipt", "show"): lambda db, args, actor: get_goods_receipt(db, args.receipt_id),
    ("goods-receipt", "list"): lambda db, args, actor: list_goods_receipts(
        db, purchase_order_id=args.purchase_order_id
    ),
}

dispatch = make_dispatch(_HANDLERS)
