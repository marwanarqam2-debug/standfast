"""CLI: cross-hire commands and reports."""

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


def test_cli_cross_hire_flow(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "component",
        "add",
        "--sku",
        "TUBE-48",
        "--name",
        "Tube",
        "--category",
        "tube",
        "--stock",
        "5",
        "--weekly-rate",
        "10.00",
        "--replacement-cost",
        "50.00",
        as_json=True,
    )
    assert code == 0, out
    code, out, _ = cli(
        "cross-hire",
        "create",
        "--supplier",
        "Rival Hire Co",
        "--sku",
        "TUBE-48",
        "--quantity",
        "10",
        "--weekly-rate",
        "6.00",
        "--from",
        "2026-02-02",
        "--to",
        "2026-02-16",
        as_json=True,
    )
    assert code == 0
    order = json.loads(out)
    assert order["reference"] == "XHO-000001"
    code, out, _ = cli(
        "cross-hire",
        "receive",
        str(order["id"]),
        "--quantity",
        "10",
        "--received",
        "2026-02-02",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["on_hand_quantity"] == 10
    code, out, _ = cli("component", "show", "TUBE-48", as_json=True)
    assert code == 0
    component = json.loads(out)
    assert component["cross_hired"] == 10 and component["available"] == 15
    code, out, _ = cli("report", "cross-hire-overdue", "--as-of", "2026-02-23", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli(
        "cross-hire",
        "return",
        str(order["id"]),
        "--quantity",
        "10",
        "--returned",
        "2026-02-23",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "returned"
