"""Settings through the CLI, text and JSON, exit codes."""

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
    return run


def test_settings_list_get_set(cli) -> None:
    code, out, _ = cli("settings", "list", as_json=True)
    assert code == 0
    rows = json.loads(out)
    assert {row["key"] for row in rows} >= {"company.name", "defaults.tax_rate_basis_points"}
    code, out, _ = cli("settings", "set", "company.name", "Acme Scaffold Ltd")
    assert code == 0 and "Acme Scaffold Ltd" in out
    code, out, _ = cli("settings", "get", "company.name", as_json=True)
    assert json.loads(out)["source"] == "stored"
    code, out, _ = cli("settings", "set", "defaults.transport_base_cents", "62.50", as_json=True)
    assert json.loads(out)["value"] == 6250


def test_settings_errors(cli) -> None:
    code, _, err = cli("settings", "get", "nope.key")
    assert code == 1 and "setting_unknown" in err
    code, _, err = cli("settings", "set", "defaults.tax_rate_basis_points", "99999")
    assert code == 2
    code, _, _ = cli("settings", "set", "company.name", "Acme", actor=None)
    assert code == 2


def test_tax_default_from_settings_snapshotted(cli) -> None:
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    assert cli("settings", "set", "defaults.tax_rate_basis_points", "2000")[0] == 0
    code, out, _ = cli("invoice", "create", "--customer-id", "1", as_json=True)
    assert code == 0 and json.loads(out)["tax_rate_basis_points"] == 2000
    # Explicit flag wins, and changing the setting does not reprice history.
    code, out, _ = cli(
        "invoice", "create", "--customer-id", "1", "--tax-rate-bp", "500", as_json=True
    )
    assert json.loads(out)["tax_rate_basis_points"] == 500
    assert cli("settings", "set", "defaults.tax_rate_basis_points", "0")[0] == 0
    code, out, _ = cli("invoice", "show", "1", as_json=True)
    assert json.loads(out)["tax_rate_basis_points"] == 2000


def test_payment_terms_default_from_settings(cli) -> None:
    assert cli("settings", "set", "defaults.payment_terms_days", "14")[0] == 0
    code, out, _ = cli("customer", "add", "--name", "Acme", as_json=True)
    assert code == 0 and json.loads(out)["payment_terms_days"] == 14
    code, out, _ = cli(
        "customer", "add", "--name", "Beta", "--payment-terms-days", "7", as_json=True
    )
    assert json.loads(out)["payment_terms_days"] == 7
    code, out, _ = cli("supplier", "add", "--name", "SteelCo", as_json=True)
    assert code == 0 and json.loads(out)["payment_terms_days"] == 14


def test_transport_tariff_default_from_settings(cli) -> None:
    assert cli("customer", "add", "--name", "Acme")[0] == 0
    assert cli("settings", "set", "defaults.transport_base_cents", "62.50")[0] == 0
    code, out, _ = cli(
        "hire",
        "create",
        "--customer-id",
        "1",
        "--start",
        "2026-02-02",
        "--expected-end",
        "2026-02-16",
        as_json=True,
    )
    assert code == 0
    assert (
        cli(
            "component",
            "add",
            "--sku",
            "BOARD-225",
            "--name",
            "Board",
            "--category",
            "board",
            "--stock",
            "100",
        )[0]
        == 0
    )
    assert cli("hire", "add-line", "1", "--sku", "BOARD-225", "--quantity", "10")[0] == 0
    assert cli("hire", "reserve", "1")[0] == 0
    code, out, err = cli(
        "delivery",
        "plan",
        "--kind",
        "delivery",
        "--hire-id",
        "1",
        "--date",
        "2026-02-02",
        "--window-start",
        "08:00",
        "--window-end",
        "10:00",
        "--distance-km",
        "10",
        as_json=True,
    )
    assert code == 0, err
    delivery = json.loads(out)
    assert delivery["base_rate_cents"] == 6250  # from settings
    assert delivery["per_km_rate_cents"] == 150  # registry default
    assert delivery["charge_cents"] == 6250 + 1500
