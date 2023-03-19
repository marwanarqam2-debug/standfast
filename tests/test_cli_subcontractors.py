"""CLI: subcontractor, work-order and sub-invoice commands."""

from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):  # type: ignore[no-untyped-def]
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False):  # type: ignore[no-untyped-def]
        args = ["--db", db_path]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def test_cli_subcontractor_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli("customer", "add", "--name", "Acme", as_json=True)
    assert code == 0
    customer = json.loads(out)
    code, out, _ = cli(
        "hire",
        "create",
        "--customer-id",
        str(customer["id"]),
        "--start",
        "2026-02-02",
        "--expected-end",
        "2026-02-16",
        as_json=True,
    )
    assert code == 0, out
    hire = json.loads(out)
    code, out, _ = cli(
        "subcontractor",
        "create",
        "--name",
        "Acme Scaffolds",
        "--trade",
        "erect",
        "--day-rate",
        "250.00",
        "--insurance-expires",
        "2026-12-31",
        as_json=True,
    )
    assert code == 0
    firm = json.loads(out)
    assert firm["reference"] == "SUB-000001"
    code, out, _ = cli(
        "work-order",
        "issue",
        "--subcontractor-id",
        str(firm["id"]),
        "--description",
        "erect",
        "--agreed-price",
        "1500.00",
        "--scheduled",
        "2026-02-03",
        "--hire-id",
        str(hire["id"]),
        as_json=True,
    )
    assert code == 0
    order = json.loads(out)
    code, _, err = cli(
        "work-order",
        "complete",
        str(order["id"]),
        "--completed",
        "2026-02-05",
        as_json=True,
    )
    assert code == 1 and "work_order_segregation" in err
    code, out, _ = cli(
        "work-order",
        "complete",
        str(order["id"]),
        "--completed",
        "2026-02-05",
        actor="pat",
        as_json=True,
    )
    assert code == 0
    code, out, _ = cli(
        "sub-invoice",
        "receive",
        "--work-order-id",
        str(order["id"]),
        "--their-reference",
        "INV-9",
        "--amount",
        "1500.00",
        "--received",
        "2026-02-10",
        "--due",
        "2026-03-12",
        as_json=True,
    )
    assert code == 0
    invoice = json.loads(out)
    code, out, _ = cli("sub-invoice", "match", str(invoice["id"]), as_json=True)
    assert code == 0 and json.loads(out)["status"] == "matched"
    code, out, _ = cli("report", "subcontractor-spend", "--year", "2026", as_json=True)
    assert code == 0 and json.loads(out)[0]["committed_cents"] == 150_000
