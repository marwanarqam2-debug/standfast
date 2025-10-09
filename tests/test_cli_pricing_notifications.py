from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, as_json: bool = False, actor: str | None = "sam"):
        args = ["--db", db_path]
        if actor:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    assert run("init")[0] == 0
    assert run("customer", "add", "--name", "Acme", "--email", "a@example.com")[0] == 0
    assert (
        run(
            "component",
            "add",
            "--sku",
            "TUBE-48",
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
            "--weight-grams",
            "10000",
            "--volume-litres",
            "10",
        )[0]
        == 0
    )
    return run


def test_pricing_cli_flow(cli) -> None:
    code, out, _ = cli("pricing", "list-create", "--name", "Trade", as_json=True)
    assert code == 0 and json.loads(out)["status"] == "draft"
    assert cli("pricing", "item-set", "1", "--sku", "TUBE-48", "--weekly-rate", "8.00")[0] == 0
    assert cli("pricing", "list-status", "1", "active")[0] == 0
    code, out, _ = cli("pricing", "list-show", "1", as_json=True)
    assert json.loads(out)["items"][0]["weekly_rate_cents"] == 800
    assert (
        cli(
            "pricing",
            "customer",
            "1",
            "--tier",
            "trade",
            "--discount-bp",
            "1000",
            "--price-list-id",
            "1",
        )[0]
        == 0
    )
    assert cli("pricing", "duration-discount", "--min-weeks", "4", "--discount-bp", "500")[0] == 0
    code, out, _ = cli("pricing", "duration-discounts", as_json=True)
    assert json.loads(out)[0]["min_weeks"] == 4
    # Hire line snapshots 800 -> 720 -> 684 for a 6-week hire.
    assert (
        cli(
            "hire",
            "create",
            "--customer-id",
            "1",
            "--start",
            "2026-01-05",
            "--expected-end",
            "2026-02-16",
        )[0]
        == 0
    )
    code, out, _ = cli(
        "hire", "add-line", "1", "--sku", "TUBE-48", "--quantity", "10", as_json=True
    )
    assert json.loads(out)["weekly_rate_cents"] == 684
    code, out, _ = cli(
        "pricing",
        "bulk-adjust",
        "--change-bp",
        "1000",
        "--price-list-id",
        "1",
        "--dry-run",
        as_json=True,
    )
    assert json.loads(out)["changes"][0]["new_rate_cents"] == 880
    code, out, _ = cli("pricing", "margin", "--price-list-id", "1", as_json=True)
    assert json.loads(out)["components"][0]["payback_weeks"] == 7
    code, out, _ = cli("pricing", "history", "--sku", "TUBE-48", as_json=True)
    assert len(json.loads(out)) == 1  # dry-run wrote no history
    code, _, err = cli("pricing", "list-show", "99")
    assert code == 1 and "price_list_not_found" in err


def test_hire_variation_cli(cli) -> None:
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
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "TUBE-48", "--quantity", "10")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    code, out, _ = cli(
        "hire",
        "extend",
        "1",
        "--expected-end",
        "2026-02-02",
        "--reason",
        "weather",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["expected_end_date"] == "2026-02-02"
    code, out, _ = cli(
        "hire",
        "vary-line",
        "1",
        "--sku",
        "TUBE-48",
        "--quantity",
        "20",
        "--reason",
        "extra",
        as_json=True,
    )
    assert json.loads(out)["lines"][0]["quantity"] == 20
    code, out, _ = cli("hire", "early-credit", "1", "--actual-end", "2026-01-19", as_json=True)
    credit = json.loads(out)
    assert credit["weeks_saved"] == 2  # expected 4 weeks, actual 2
    assert credit["credit_cents"] == 2 * 20 * 1000
    code, out, _ = cli("hire", "variations", "1", as_json=True)
    actions = [row["action"] for row in json.loads(out)]
    assert "hire.extend" in actions and "hire.variation" in actions
    code, _, _ = cli("hire", "extend", "1", "--expected-end", "2026-01-01", "--reason", "backwards")
    assert code == 2


def test_notify_cli_flow(cli) -> None:
    code, out, _ = cli("notify", "install-defaults", as_json=True)
    assert code == 0 and len(json.loads(out)["installed"]) == 40
    assert cli("notify", "install-defaults")[0] == 0
    code, out, _ = cli("notify", "templates", as_json=True)
    assert len(json.loads(out)) == 40
    # Invoice, issue, queue, render, mark sent.
    assert cli("invoice", "create", "--customer-id", "1", "--payment-terms-days", "0")[0] == 0
    assert (
        cli(
            "invoice",
            "add-line",
            "1",
            "--kind",
            "manual",
            "--description",
            "Hire",
            "--quantity",
            "1",
            "--unit-price",
            "100.00",
        )[0]
        == 0
    )
    assert cli("invoice", "issue", "1", "--date", "2026-01-01")[0] == 0
    code, out, _ = cli("notify", "invoice-issued", "1", as_json=True)
    assert json.loads(out)["queued"] == 1
    code, out, _ = cli("notify", "list", "--status", "queued", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, _ = cli("notify", "render", "1", as_json=True)
    assert "INV-" in json.loads(out)["subject"]
    code, out, _ = cli("notify", "mark-sent", "1", as_json=True)
    assert json.loads(out)["status"] == "sent"
    # Dunning at 20 days overdue queues two stages, idempotently.
    code, out, _ = cli("notify", "dunning", "--as-of", "2026-01-21", as_json=True)
    assert json.loads(out)["queued"] == 2
    code, out, _ = cli("notify", "dunning", "--as-of", "2026-01-21", as_json=True)
    assert json.loads(out)["queued"] == 0
    code, out, _ = cli("notify", "cancel", "2", "--reason", "duplicate", as_json=True)
    assert json.loads(out)["status"] == "cancelled"
    code, out, _ = cli("notify", "preferences", "1", "--channel", "sms", "--opt-out", as_json=True)
    assert json.loads(out)["notifications_opt_out"] == 1
    code, _, err = cli("notify", "show", "99")
    assert code == 1 and "notification_not_found" in err
