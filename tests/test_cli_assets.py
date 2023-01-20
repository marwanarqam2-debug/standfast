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


def test_cli_asset_flow(cli, tmp_path) -> None:
    assert cli("init")[0] == 0
    code, out, _ = cli(
        "asset",
        "create",
        "--kind",
        "equipment",
        "--name",
        "Forklift",
        "--acquired",
        "2026-01-15",
        "--cost",
        "1200.00",
        "--residual",
        "120.00",
        "--life-months",
        "12",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["reference"] == "FA-000001"
    code, out, _ = cli("asset", "depreciate", "--period", "2026-02", as_json=True)
    assert code == 0
    assert json.loads(out)["posted_total_cents"] == 9_000
    code, out, _ = cli("asset", "depreciate", "--period", "2026-02", as_json=True)
    assert json.loads(out)["skipped_already_posted"] == 1
    code, out, _ = cli("report", "book-value", "--as-of", "2026-02-28", as_json=True)
    assert code == 0
    assert json.loads(out)["total_book_value_cents"] == 111_000
    path = str(tmp_path / "register.csv")
    code, out, _ = cli(
        "asset", "register-csv", "--path", path, "--as-of", "2026-02-28", as_json=True
    )
    assert code == 0
    assert json.loads(out)["asset_count"] == 1
    code, out, _ = cli(
        "asset",
        "dispose",
        "1",
        "--disposed-on",
        "2026-03-10",
        "--proceeds",
        "1150.00",
        "--reason",
        "sold",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["disposal_gain_loss_cents"] == 4_000


def test_cli_asset_errors(cli) -> None:
    assert cli("init")[0] == 0
    code, _, err = cli("asset", "show", "999")
    assert code == 1
    assert "asset_not_found" in err
    code, _, err = cli("asset", "depreciate", "--period", "Feb-2026")
    assert code == 2
    assert "period_invalid" in err
