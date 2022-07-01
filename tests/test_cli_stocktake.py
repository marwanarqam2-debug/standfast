"""CLI end-to-end: stocktake count, recount, variance, approval."""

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


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("yard", "add", "--name", "North Yard")[0] == 0
    assert cli("location", "add", "--yard-id", "1", "--code", "A1")[0] == 0
    assert (
        cli(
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
            "--replacement-cost",
            "18.00",
        )[0]
        == 0
    )
    assert (
        cli(
            "component-location",
            "put-away",
            "--sku",
            "TUBE-48",
            "--location-id",
            "1",
            "--quantity",
            "100",
        )[0]
        == 0
    )


def test_stocktake_cli_full_flow(cli) -> None:
    seed(cli)
    code, out, _ = cli(
        "stocktake",
        "create",
        "--yard-id",
        "1",
        "--blind",
        "--recount-threshold-units",
        "5",
        as_json=True,
    )
    assert code == 0
    stocktake = json.loads(out)
    assert stocktake["reference"] == "ST-000001"
    assert stocktake["blind_count"] is True
    code, out, _ = cli("stocktake", "sheet", "1", as_json=True)
    sheet = json.loads(out)
    assert sheet["expected_hidden"] is True
    assert "expected_quantity" not in sheet["lines"][0]
    code, out, _ = cli(
        "stocktake",
        "count",
        "1",
        "--sku",
        "TUBE-48",
        "--location-id",
        "1",
        "--quantity",
        "90",
        actor="jo",
        as_json=True,
    )
    assert code == 0
    assert "variance_quantity" not in json.loads(out)
    code, out, _ = cli("stocktake", "submit", "1", as_json=True)
    assert json.loads(out)["pending_recounts"] == 1
    code, out, _ = cli("stocktake", "recounts", "1", as_json=True)
    line_id = json.loads(out)[0]["line_id"]
    code, _, err = cli("stocktake", "recount", "1", str(line_id), "--quantity", "91", actor="jo")
    assert code == 1
    assert "stocktake_recount_same_counter" in err
    code, _, _ = cli("stocktake", "recount", "1", str(line_id), "--quantity", "91", actor="pat")
    assert code == 0
    code, out, _ = cli("stocktake", "submit", "1", as_json=True)
    assert json.loads(out)["status"] == "review"
    code, out, _ = cli("stocktake", "variance", "1", as_json=True)
    variance = json.loads(out)
    assert variance["totals"]["shrinkage_units"] == 9
    assert variance["totals"]["shrinkage_value_cents"] == -9 * 1800
    code, out, _ = cli("stocktake", "variance", "1")
    assert code == 0
    assert "shrinkage" in out
    code, _, err = cli("stocktake", "approve", "1", actor="jo")
    assert code == 1
    assert "stocktake_approver_counted" in err
    code, out, _ = cli("stocktake", "approve", "1", actor="manager", as_json=True)
    assert code == 0
    assert json.loads(out)["status"] == "approved"
    code, out, _ = cli("component", "show", "TUBE-48", as_json=True)
    assert json.loads(out)["stock_total"] == 91
    code, out, _ = cli("stocktake", "list", "--status", "approved", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, _ = cli("stocktake", "show", "1")
    assert code == 0
    assert "ST-000001" in out


def test_stocktake_cli_cancel_and_errors(cli) -> None:
    seed(cli)
    assert cli("stocktake", "create", "--location-id", "1")[0] == 0
    code, _, err = cli("stocktake", "create", "--location-id", "1")
    assert code == 1
    assert "stocktake_overlap" in err
    code, out, _ = cli("stocktake", "cancel", "1", "--reason", "rain stopped play")
    assert code == 0
    assert "cancelled" in out
    code, _, err = cli("stocktake", "show", "99")
    assert code == 1
    assert "stocktake_not_found" in err
    code, _, err = cli("stocktake", "create", "--location-id", "1", actor=None)
    assert code == 2
    assert "actor_required" in err
