from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False):
        args = ["--db", db_path]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def seed_returned_hire(cli) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "customer",
        "add",
        "--name",
        "Acme Builders",
        "--credit-limit",
        "1000.00",
        "--payment-terms-days",
        "14",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["payment_terms_days"] == 14
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-48-3M",
            "--name",
            "Steel tube 3.0 m",
            "--category",
            "tube",
            "--stock",
            "100",
            "--weekly-rate",
            "0.85",
            "--replacement-cost",
            "18.00",
        )[0]
        == 0
    )
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-01-05",
            "--expected-end",
            "2026-01-19",
            "--deposit",
            "50.00",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-48-3M", "--quantity", "10")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("hire", "dispatch", "1")[0] == 0
    assert (
        cli(
            "hire",
            "return",
            "1",
            "--sku",
            "TUBE-48-3M",
            "--returned",
            "7",
            "--damaged",
            "2",
            "--lost",
            "1",
            "--date",
            "2026-01-18",
        )[0]
        == 0
    )


def test_invoice_from_hire_flow(cli) -> None:
    seed_returned_hire(cli)
    code, out, _ = cli("invoice", "from-hire", "1", "--tax-rate-bp", "2000", as_json=True)
    assert code == 0
    invoice = json.loads(out)
    assert invoice["reference"] == "INV-000001"
    assert invoice["status"] == "draft"
    assert invoice["subtotal_cents"] == 7100
    assert invoice["tax_cents"] == 1420
    assert invoice["deposit_applied_cents"] == 5000
    assert invoice["total_cents"] == 3520
    assert invoice["payment_terms_days"] == 14

    code, out, _ = cli("invoice", "issue", "1", "--date", "2026-01-20", as_json=True)
    assert code == 0
    issued = json.loads(out)
    assert issued["status"] == "issued"
    assert issued["due_on"] == "2026-02-03"

    code, out, _ = cli(
        "invoice",
        "pay",
        "1",
        "--amount",
        "10.00",
        "--date",
        "2026-01-25",
        "--method",
        "card",
        "--reference",
        "CARD-1",
        as_json=True,
    )
    assert code == 0
    paid = json.loads(out)
    assert paid["status"] == "part_paid"
    assert paid["balance_cents"] == 2520
    assert paid["payment"]["reference"] == "CARD-1"

    code, out, _ = cli("invoice", "show", "1", "--as-of", "2026-01-26", as_json=True)
    shown = json.loads(out)
    assert shown["status"] == "part_paid"
    assert {line["kind"] for line in shown["lines"]} == {"hire", "damage", "loss"}
    assert len(shown["payments"]) == 1

    # Text output carries the reference and decimal balance.
    code, out, _ = cli("invoice", "show", "1", "--as-of", "2026-03-01")
    assert code == 0
    assert "INV-000001" in out
    assert "status=overdue" in out
    assert "balance=25.20" in out
    assert "line" in out and "damage" in out

    code, out, _ = cli(
        "invoice", "list", "--status", "overdue", "--as-of", "2026-03-01", as_json=True
    )
    assert [row["reference"] for row in json.loads(out)] == ["INV-000001"]

    code, out, _ = cli("report", "ageing", "--as-of", "2026-03-01", as_json=True)
    ageing = json.loads(out)
    buckets = {bucket["bucket"]: bucket for bucket in ageing["buckets"]}
    assert buckets["1-30"]["balance_cents"] == 2520  # due 3 Feb, 26 days overdue
    assert ageing["total_balance_cents"] == 2520

    code, out, _ = cli("report", "overdue-invoices", "--as-of", "2026-03-01", as_json=True)
    overdue = json.loads(out)
    assert overdue[0]["days_overdue"] == 26
    assert overdue[0]["payment_state"] == "part_paid"

    code, out, _ = cli("customer", "statement", "1", as_json=True)
    statement = json.loads(out)
    assert statement["balance_cents"] == 2520
    assert statement["total_invoiced_cents"] == 3520
    assert statement["total_paid_cents"] == 1000
    assert statement["open_invoice_count"] == 1

    code, out, _ = cli("report", "exposure", "--as-of", "2026-03-01", as_json=True)
    exposure = json.loads(out)
    assert exposure[0]["unpaid_balance_cents"] == 2520
    assert exposure[0]["overdue_balance_cents"] == 2520
    assert exposure[0]["credit_limit_cents"] == 100_000
    assert exposure[0]["credit_headroom_cents"] == 100_000 - 2520

    # Settle in full; the statement balances to zero.
    assert cli("invoice", "pay", "1", "--amount", "25.20", "--date", "2026-03-02")[0] == 0
    code, out, _ = cli("customer", "statement", "1", as_json=True)
    assert json.loads(out)["balance_cents"] == 0


def test_manual_invoice_and_credit_note_flow(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    code, out, _ = cli(
        "invoice", "create", "--customer-id", "1", "--tax-rate-bp", "2000", as_json=True
    )
    assert code == 0
    assert json.loads(out)["reference"] == "INV-000001"
    assert (
        cli(
            "invoice",
            "add-line",
            "1",
            "--description",
            "Delivery",
            "--quantity",
            "1",
            "--unit-price",
            "45.00",
            "--kind",
            "transport",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "invoice",
        "add-line",
        "1",
        "--description",
        "Extra boards",
        "--quantity",
        "10",
        "--weeks",
        "2",
        "--unit-price",
        "1.20",
        as_json=True,
    )
    invoice = json.loads(out)
    assert invoice["subtotal_cents"] == 4500 + 2400
    assert invoice["total_cents"] == 6900 + 1380

    # Remove the transport line again while still draft.
    line_id = invoice["lines"][0]["id"]
    code, out, _ = cli("invoice", "remove-line", "1", str(line_id), as_json=True)
    assert json.loads(out)["subtotal_cents"] == 2400

    assert cli("invoice", "issue", "1", "--date", "2026-02-01")[0] == 0
    code, out, _ = cli(
        "invoice",
        "credit-note",
        "1",
        "--amount",
        "8.80",
        "--reason",
        "Boards short",
        "--date",
        "2026-02-03",
        as_json=True,
    )
    credited = json.loads(out)
    assert credited["credit_note"]["reference"] == "CN-000001"
    assert credited["balance_cents"] == 2880 - 880

    code, out, _ = cli(
        "invoice", "pay", "1", "--amount", "20.00", "--date", "2026-02-10", as_json=True
    )
    assert json.loads(out)["status"] == "paid"


def test_invoice_cli_exit_codes(cli) -> None:
    seed_returned_hire(cli)
    assert cli("invoice", "from-hire", "1")[0] == 0

    # Paying a draft: well-formed request, negative answer.
    code, _, err = cli("invoice", "pay", "1", "--amount", "1.00", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "invoice_not_payable"

    # Duplicate invoice for the hire: conflict.
    code, _, err = cli("invoice", "from-hire", "1", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "invoice_hire_already_invoiced"

    assert cli("invoice", "issue", "1", "--date", "2026-01-20")[0] == 0
    # Overpayment refused with exit 1; total without tax is 21.00.
    code, _, err = cli("invoice", "pay", "1", "--amount", "21.01", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "payment_exceeds_balance"

    assert cli("invoice", "pay", "1", "--amount", "1.00", "--date", "2026-01-21")[0] == 0
    code, _, err = cli("invoice", "void", "1", "--reason", "Redo", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "invoice_void_has_payments"

    # Unknown invoice: 1. Bad tax rate and missing actor: 2.
    code, _, err = cli("invoice", "show", "999", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "invoice_not_found"
    code, _, err = cli(
        "invoice", "create", "--customer-id", "1", "--tax-rate-bp", "10001", as_json=True
    )
    assert code == 2
    assert json.loads(err)["error"]["code"] == "tax_rate_invalid"
    code, _, err = cli("invoice", "create", "--customer-id", "1", actor=None)
    assert code == 2
    assert "actor_required" in err
    code, _, err = cli("invoice", "pay", "1", "--amount", "1.005", as_json=True)
    assert code == 2
    assert json.loads(err)["error"]["code"] == "money_fractional_cent"
    code, _, err = cli("customer", "statement", "999", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "customer_not_found"


def test_text_reports_and_statement_render(cli) -> None:
    seed_returned_hire(cli)
    assert cli("invoice", "from-hire", "1", "--tax-rate-bp", "2000")[0] == 0
    assert cli("invoice", "issue", "1", "--date", "2026-01-20")[0] == 0

    code, out, _ = cli("report", "ageing", "--as-of", "2026-03-01")
    assert code == 0
    assert "bucket bucket=1-30" in out
    assert "balance=35.20" in out
    assert "invoice" in out and "INV-000001" in out

    code, out, _ = cli("customer", "statement", "1")
    assert code == 0
    assert "entry" in out and "kind=invoice" in out
    assert "running_balance=35.20" in out

    code, out, _ = cli("report", "exposure", "--as-of", "2026-03-01")
    assert code == 0
    assert "customer_name=Acme Builders" in out
    assert "unpaid_balance=35.20" in out

    code, out, _ = cli("report", "overdue-invoices", "--as-of", "2026-01-21")
    assert code == 0
    assert out.strip() == "(none)"


def test_from_hire_cli_validation_exit_codes(cli) -> None:
    seed_returned_hire(cli)
    code, _, err = cli("invoice", "from-hire", "1", "--tax-rate-bp", "-5", as_json=True)
    assert code == 2
    assert json.loads(err)["error"]["code"] == "tax_rate_invalid"
    code, _, err = cli("invoice", "from-hire", "1", "--payment-terms-days", "400", as_json=True)
    assert code == 2
    assert json.loads(err)["error"]["code"] == "payment_terms_invalid"
    code, _, err = cli("invoice", "from-hire", "999", as_json=True)
    assert code == 1
    assert json.loads(err)["error"]["code"] == "hire_not_found"
