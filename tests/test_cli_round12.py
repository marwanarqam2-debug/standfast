"""CLI behaviour for the round-12 commands added after the first CLI tests."""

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


def seed_contract(cli) -> None:
    assert cli("init")[0] == 0
    assert (
        cli(
            "customer",
            "add",
            "--name",
            "Acme",
            "--credit-limit",
            "100000.00",
            "--email",
            "ops@acme.example",
        )[0]
        == 0
    )
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-1",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "100",
            "--weekly-rate",
            "10.00",
            "--replacement-cost",
            "50.00",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "contract",
        "create",
        "--customer-id",
        "1",
        "--title",
        "Framework",
        "--starts",
        "2026-01-01",
        "--ends",
        "2026-12-31",
        "--min-spend",
        "1000.00",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["reference"] == "FC-000001"
    assert (
        cli("contract", "rebate-tier", "1", "--threshold", "100.00", "--rebate-bp", "500")[0] == 0
    )
    assert cli("contract", "activate", "1")[0] == 0


def test_cli_contract_renew_shortfall_and_reports(cli) -> None:
    seed_contract(cli)
    code, out, _ = cli("contract", "spend-by-month", "1", as_json=True)
    assert code == 0 and len(json.loads(out)) == 12
    code, out, _ = cli("report", "rebate-liability", as_json=True)
    assert code == 0 and json.loads(out)["liability_cents"] == 0
    code, out, err = cli("contract", "shortfall-invoice", "1", "--as-of", "2026-06-01")
    assert code == 1 and "contract_shortfall_early" in err
    code, out, _ = cli("contract", "shortfall-invoice", "1", "--as-of", "2027-01-15", as_json=True)
    assert code == 0 and json.loads(out)["subtotal_cents"] == 100_000
    code, out, _ = cli(
        "contract",
        "renew",
        "1",
        "--starts",
        "2027-01-01",
        "--ends",
        "2027-12-31",
        as_json=True,
    )
    renewed = json.loads(out)
    assert code == 0 and renewed["status"] == "draft"
    assert renewed["rebate_tiers"][0]["rebate_basis_points"] == 500
    code, out, _ = cli("document", "framework-contract", "1")
    assert code == 0 and "Framework Contract Summary" in out


def test_cli_call_off_line_amendment_and_reminders(cli) -> None:
    seed_contract(cli)
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "BD-13",
            "--name",
            "Board",
            "--category",
            "board",
            "--stock",
            "50",
            "--weekly-rate",
            "1.00",
            "--replacement-cost",
            "5.00",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "call-off",
        "create",
        "--contract-id",
        "1",
        "--required-from",
        "2026-03-02",
        "--required-to",
        "2026-03-16",
        "--line",
        "TUBE-1:10",
        as_json=True,
    )
    assert code == 0
    code, out, _ = cli(
        "call-off", "add-line", "1", "--sku", "BD-13", "--quantity", "5", as_json=True
    )
    assert code == 0 and len(json.loads(out)["lines"]) == 2
    code, out, _ = cli("call-off", "remove-line", "1", "--sku", "BD-13", as_json=True)
    assert code == 0 and len(json.loads(out)["lines"]) == 1
    assert cli("notify", "install-defaults")[0] == 0
    code, out, _ = cli("notify", "contract-reminders", "--as-of", "2026-12-06", as_json=True)
    assert code == 0 and json.loads(out)["queued"] == 2


def test_cli_asset_range_capitalise_and_reports(cli) -> None:
    assert cli("init")[0] == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "TUBE-1",
            "--name",
            "Tube",
            "--category",
            "tube",
            "--stock",
            "0",
            "--weekly-rate",
            "10.00",
            "--replacement-cost",
            "50.00",
        )[0]
        == 0
    )
    assert cli("supplier", "add", "--name", "SteelCo")[0] == 0
    assert (
        cli(
            "supplier",
            "price",
            "1",
            "--sku",
            "TUBE-1",
            "--unit-price",
            "9.00",
            "--lead-days",
            "7",
        )[0]
        == 0
    )
    assert cli("purchase-order", "create", "--supplier-id", "1")[0] == 0
    assert cli("purchase-order", "add-line", "1", "--sku", "TUBE-1", "--quantity", "100")[0] == 0
    assert cli("purchase-order", "send", "1", "--date", "2026-01-05")[0] == 0
    code, out, err = cli(
        "purchase-order",
        "receive",
        "1",
        "--line",
        "TUBE-1:100",
        "--date",
        "2026-01-12",
        as_json=True,
    )
    assert code == 0, err
    code, out, _ = cli(
        "asset",
        "capitalise-receipt",
        "1",
        "--sku",
        "TUBE-1",
        "--life-months",
        "120",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["cost_cents"] == 90_000
    code, out, _ = cli(
        "asset",
        "depreciate-range",
        "--from",
        "2026-02",
        "--to",
        "2026-04",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["posted"] == 3
    code, out, _ = cli("report", "depreciation-by-month", "--year", "2026", as_json=True)
    assert code == 0 and json.loads(out)[1]["total_cents"] == 750
    code, out, _ = cli(
        "report",
        "depreciation-forecast",
        "--from-period",
        "2026-05",
        "--months",
        "2",
        as_json=True,
    )
    assert code == 0 and json.loads(out)[0]["scheduled_cents"] == 750
    assert (
        cli(
            "asset",
            "dispose",
            "1",
            "--disposed-on",
            "2026-05-01",
            "--proceeds",
            "800.00",
            "--reason",
            "sold",
        )[0]
        == 0
    )
    code, out, _ = cli("report", "disposals", "--year", "2026", as_json=True)
    assert code == 0 and json.loads(out)["count"] == 1
    code, out, _ = cli("report", "forecast-summary", as_json=True)
    assert code == 0


def test_cli_contract_rebate_flow_and_lifecycle(cli) -> None:
    seed_contract(cli)
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-02-02",
            "--expected-end",
            "2026-02-16",
            "--contract-id",
            "1",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-1", "--quantity", "30")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    assert cli("invoice", "from-hire", "1")[0] == 0
    assert cli("invoice", "issue", "1", "--date", "2026-02-20")[0] == 0
    code, out, _ = cli(
        "contract",
        "spend",
        "1",
        "--from",
        "2026-01-01",
        "--to",
        "2026-03-31",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["net_spend_cents"] == 60_000
    code, out, _ = cli(
        "contract",
        "rebate-preview",
        "1",
        "--from",
        "2026-01-01",
        "--to",
        "2026-03-31",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["rebate_cents"] == 3_000
    code, out, _ = cli(
        "contract",
        "rebate-accrue",
        "1",
        "--from",
        "2026-01-01",
        "--to",
        "2026-03-31",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "accrued"
    code, out, _ = cli("contract", "accruals", "1", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli("report", "rebate-liability", as_json=True)
    assert json.loads(out)["liability_cents"] == 3_000
    code, out, _ = cli(
        "contract",
        "rebate-credit",
        "1",
        "--invoice-id",
        "1",
        "--issued-on",
        "2026-04-05",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "credited"
    code, out, _ = cli("contract", "show", "1", "--as-of", "2026-04-06", as_json=True)
    assert code == 0 and json.loads(out)["derived_status"] == "active"
    code, out, _ = cli("contract", "list", "--status", "active", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    # Renewed draft: tier removal is draft-only.
    assert cli("contract", "renew", "1", "--starts", "2027-01-01", "--ends", "2027-12-31")[0] == 0
    assert cli("contract", "rebate-tier-remove", "2", "--threshold", "100.00")[0] == 0
    assert cli("contract", "terminate", "1", "--reason", "customer insolvency")[0] == 0
    code, out, _ = cli("contract", "show", "1", as_json=True)
    assert json.loads(out)["derived_status"] == "terminated"


def test_cli_call_off_show_list_cancel(cli) -> None:
    seed_contract(cli)
    code, _, err = cli(
        "call-off",
        "create",
        "--contract-id",
        "1",
        "--required-from",
        "2026-03-02",
        "--required-to",
        "2026-03-16",
        "--line",
        "TUBE-1:many",
    )
    assert code == 2 and "call_off_line_format" in err
    assert (
        cli(
            "call-off",
            "create",
            "--contract-id",
            "1",
            "--required-from",
            "2026-03-02",
            "--required-to",
            "2026-03-16",
            "--line",
            "TUBE-1:10",
        )[0]
        == 0
    )
    code, out, _ = cli("call-off", "show", "1", as_json=True)
    assert code == 0 and json.loads(out)["status"] == "draft"
    code, out, _ = cli("call-off", "list", "--contract-id", "1", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    assert cli("call-off", "cancel", "1", "--reason", "no longer needed")[0] == 0
    code, out, _ = cli("call-off", "list", "--status", "cancelled", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
