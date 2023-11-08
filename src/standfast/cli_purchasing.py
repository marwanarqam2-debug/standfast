"""CLI commands for suppliers, purchase orders and goods receipts.

All rules live in the domain services; this module only parses
arguments -- decimal money and ISO dates at the edge, ``SKU:QTY``
receipt lines -- and passes them through.
"""

from __future__ import annotations

import argparse
from typing import Any

from standfast.analytics.purchasing import (
    purchase_order_ageing,
    reorder_suggestions,
    supplier_report,
)
from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
)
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


_SUPPLIER_ID = ("supplier_id", {"type": int})
_ORDER_ID = ("purchase_order_id", {"type": int})
_SKU = ("--sku", {"required": True})
_NOTES: tuple[str, dict[str, Any]] = ("--notes", {})
_CONTACT: tuple[tuple[str, dict[str, Any]], ...] = (
    ("--contact-name", {}),
    ("--email", {}),
    ("--phone", {}),
    ("--address", {}),
)

_SUPPLIER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "add",
        "add a supplier",
        (
            ("--name", {"required": True}),
            *_CONTACT,
            ("--payment-terms-days", {"type": int, "help": "default: settings"}),
            _NOTES,
        ),
    ),
    ("list", "list suppliers", (("--status", {"choices": ["active", "inactive"]}),)),
    ("show", "show a supplier with its price list", (_SUPPLIER_ID,)),
    (
        "update",
        "update supplier details",
        (_SUPPLIER_ID, ("--name", {}), *_CONTACT, ("--payment-terms-days", {"type": int}), _NOTES),
    ),
    (
        "status",
        "activate or deactivate a supplier",
        (_SUPPLIER_ID, ("status", {"choices": ["active", "inactive"]})),
    ),
    (
        "price",
        "set a supplier price for a component",
        (
            _SUPPLIER_ID,
            _SKU,
            ("--unit-price", {"required": True, "help": "decimal amount per unit"}),
            ("--lead-days", {"type": int, "default": 0}),
            ("--minimum-order-quantity", {"type": int, "default": 1}),
            ("--supplier-sku", {}),
        ),
    ),
    (
        "prices",
        "list supplier prices, cheapest first",
        (
            ("--supplier-id", {"type": int}),
            ("--sku", {}),
            ("--include-inactive", {"action": "store_true"}),
        ),
    ),
    ("unprice", "withdraw a supplier price", (_SUPPLIER_ID, _SKU)),
)

_ORDER_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "create",
        "draft a purchase order",
        (
            ("--supplier-id", {"type": int, "required": True}),
            (
                "--tax-rate-bp",
                {"type": int, "help": "tax rate bp, 2000 = 20%% (default: settings)"},
            ),
            _NOTES,
        ),
    ),
    (
        "add-line",
        "add a component line to a draft order",
        (
            _ORDER_ID,
            _SKU,
            ("--quantity", {"type": int, "required": True}),
            ("--unit-price", {"help": "override the supplier price (decimal)"}),
        ),
    ),
    ("remove-line", "remove a line from a draft order", (_ORDER_ID, _SKU)),
    ("show", "show an order with its lines", (_ORDER_ID,)),
    (
        "list",
        "list purchase orders",
        (
            (
                "--status",
                {"choices": ["draft", "sent", "part_received", "received", "cancelled"]},
            ),
            ("--supplier-id", {"type": int}),
        ),
    ),
    (
        "send",
        "send a draft order to its supplier",
        (
            _ORDER_ID,
            ("--date", {"help": "sent date, ISO YYYY-MM-DD (default: today)"}),
            ("--expected", {"help": "expected date (default: sent + longest lead)"}),
        ),
    ),
    (
        "cancel",
        "cancel an order or its outstanding remainder",
        (
            _ORDER_ID,
            ("--reason", {"required": True}),
            ("--date", {"help": "cancelled date, ISO YYYY-MM-DD (default: today)"}),
        ),
    ),
    (
        "receive",
        "record goods arriving against an order",
        (
            _ORDER_ID,
            ("--line", {"action": "append", "required": True, "help": "SKU:QTY, repeatable"}),
            ("--date", {"help": "received date, ISO YYYY-MM-DD (default: today)"}),
            ("--location-id", {"type": int, "help": "put received units away serviceable here"}),
            _NOTES,
        ),
    ),
    ("receipts", "goods receipts against an order", (_ORDER_ID,)),
)

_RECEIPT_COMMANDS: tuple[CommandSpec, ...] = (
    ("show", "show one goods receipt", (("receipt_id", {"type": int}),)),
    ("list", "list goods receipts", (("--purchase-order-id", {"type": int}),)),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("reorder", "components below their reorder point", ()),
    ("suppliers", "supplier spend and lead-time performance", ()),
    (
        "purchase-order-ageing",
        "open purchase orders by age and overdue bucket",
        (("--as-of", {"help": "ISO date (default: today)"}),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "supplier", "manage suppliers", _SUPPLIER_COMMANDS)
    add_group(sub, "purchase-order", "buy replacement stock", _ORDER_COMMANDS)
    add_group(sub, "goods-receipt", "goods receipts", _RECEIPT_COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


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
