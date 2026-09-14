"""CLI end-to-end: suppliers, purchase orders, receipts and reports."""

from __future__ import annotations

import json


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-48",
            "--name",
            "Steel tube",
            "--category",
            "tube",
            "--stock",
            "10",
            "--replacement-cost",
            "18.00",
        )[0]
        == 0
    )
    assert cli("supplier", "add", "--name", "TubeCo", "--email", "sales@tubeco.example")[0] == 0
    assert (
        cli(
            "supplier",
            "price",
            "1",
            "--sku",
            "TUBE-48",
            "--unit-price",
            "15.00",
            "--lead-days",
            "5",
            "--minimum-order-quantity",
            "10",
        )[0]
        == 0
    )


def test_supplier_cli(cli) -> None:
    seed(cli)
    code, out, _ = cli("supplier", "show", "1", as_json=True)
    assert code == 0
    supplier = json.loads(out)
    assert supplier["name"] == "TubeCo"
    assert supplier["prices"][0]["unit_price_cents"] == 1500
    code, out, _ = cli("supplier", "prices", "--sku", "TUBE-48")
    assert code == 0
    assert "unit_price=15.00" in out
    assert cli("supplier", "update", "1", "--phone", "01234")[0] == 0
    code, out, _ = cli("supplier", "list", as_json=True)
    assert json.loads(out)[0]["phone"] == "01234"
    assert cli("supplier", "unprice", "1", "--sku", "TUBE-48")[0] == 0
    code, out, _ = cli("supplier", "prices", as_json=True)
    assert json.loads(out) == []
    code, _, err = cli("supplier", "show", "99")
    assert code == 1
    assert "supplier_not_found" in err
    code, _, _ = cli("supplier", "add", "--name", "NoActorCo", actor=None)
    assert code == 2


def test_purchase_order_cli_flow(cli) -> None:
    seed(cli)
    assert cli("yard", "add", "--name", "North Yard")[0] == 0
    assert cli("location", "add", "--yard-id", "1", "--code", "A1")[0] == 0
    code, out, _ = cli(
        "purchase-order",
        "create",
        "--supplier-id",
        "1",
        "--tax-rate-bp",
        "2000",
        as_json=True,
    )
    order = json.loads(out)
    assert order["reference"] == "PO-000001"
    code, out, _ = cli(
        "purchase-order",
        "add-line",
        "1",
        "--sku",
        "TUBE-48",
        "--quantity",
        "20",
        as_json=True,
    )
    order = json.loads(out)
    assert order["subtotal_cents"] == 30000
    assert order["total_cents"] == 36000
    code, out, _ = cli("purchase-order", "send", "1", "--date", "2026-01-05", as_json=True)
    order = json.loads(out)
    assert order["expected_on"] == "2026-01-10"
    code, out, _ = cli(
        "purchase-order",
        "receive",
        "1",
        "--line",
        "TUBE-48:12",
        "--date",
        "2026-01-09",
        "--location-id",
        "1",
        as_json=True,
    )
    receipt = json.loads(out)
    assert receipt["reference"] == "GRN-000001"
    assert receipt["purchase_order_status"] == "part_received"
    assert receipt["lines"][0]["location_code"] == "A1"
    code, out, _ = cli("component", "show", "TUBE-48", as_json=True)
    assert json.loads(out)["stock_total"] == 22
    # Over-receipt is a conflict (exit 1) with a stable code.
    code, _, err = cli(
        "purchase-order", "receive", "1", "--line", "TUBE-48:9", "--date", "2026-01-10"
    )
    assert code == 1
    assert "receipt_exceeds_outstanding" in err
    code, _, err = cli("purchase-order", "receive", "1", "--line", "TUBE48")
    assert code == 2
    assert "receipt_line_format_invalid" in err
    assert (
        cli("purchase-order", "receive", "1", "--line", "TUBE-48:8", "--date", "2026-01-12")[0] == 0
    )
    code, out, _ = cli("purchase-order", "show", "1")
    assert "status=received" in out
    code, out, _ = cli("purchase-order", "receipts", "1", as_json=True)
    assert len(json.loads(out)) == 2
    code, out, _ = cli("goods-receipt", "show", "2", as_json=True)
    assert json.loads(out)["total_quantity"] == 8
    code, out, _ = cli("purchase-order", "list", "--status", "received", as_json=True)
    assert len(json.loads(out)) == 1


def test_purchasing_reports_cli(cli) -> None:
    seed(cli)
    assert cli("component", "reorder-point", "TUBE-48", "--quantity", "25")[0] == 0
    code, out, _ = cli("report", "reorder", as_json=True)
    rows = json.loads(out)
    assert rows[0]["sku"] == "TUBE-48"
    assert rows[0]["available"] == 10
    assert rows[0]["suggested_quantity"] == 15
    assert rows[0]["supplier_name"] == "TubeCo"
    code, out, _ = cli("report", "reorder")
    assert "suggested_quantity=15" in out
    # Ordering and sending covers the gap; ageing then shows the order.
    assert cli("purchase-order", "create", "--supplier-id", "1")[0] == 0
    assert cli("purchase-order", "add-line", "1", "--sku", "TUBE-48", "--quantity", "20")[0] == 0
    assert cli("purchase-order", "send", "1", "--date", "2026-01-05")[0] == 0
    code, out, _ = cli("report", "reorder", as_json=True)
    assert json.loads(out) == []
    code, out, _ = cli("report", "purchase-order-ageing", "--as-of", "2026-01-20", as_json=True)
    ageing = json.loads(out)
    assert ageing[0]["bucket"] == "overdue_8_30"
    assert ageing[0]["days_overdue"] == 10
    code, out, _ = cli("report", "suppliers", as_json=True)
    assert code == 0
    suppliers = json.loads(out)
    assert suppliers[0]["ordered_value_cents"] == 30000
    assert suppliers[0]["open_orders"] == 1


def test_goods_receipt_rejects_cli(cli) -> None:
    seed(cli)
    assert cli("purchase-order", "create", "--supplier-id", "1")[0] == 0
    assert cli("purchase-order", "add-line", "1", "--sku", "TUBE-48", "--quantity", "10")[0] == 0
    assert cli("purchase-order", "send", "1", "--date", "2026-01-05")[0] == 0
    assert (
        cli("purchase-order", "receive", "1", "--line", "TUBE-48:10", "--date", "2026-01-09")[0]
        == 0
    )
    code, out, _ = cli(
        "goods-receipt",
        "rejects",
        "1",
        "--line",
        "TUBE-48:2",
        "--reason",
        "bent at the gate",
        as_json=True,
    )
    assert code == 0, out
    assert json.loads(out)["total_rejected_quantity"] == 2
    code, _, err = cli(
        "goods-receipt", "rejects", "1", "--line", "TUBE-48:9", "--reason", "too many"
    )
    assert code == 1
    assert "receipt_reject_exceeds_received" in err
