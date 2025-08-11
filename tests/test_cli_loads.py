"""Load-check CLI through the entry point, disclaimer included."""

from __future__ import annotations

import json
from collections.abc import Callable

CliRunner = Callable[..., tuple[int, str, str]]


def test_load_check_cli_flow(cli: CliRunner) -> None:
    cli("init")
    code, out, _ = cli(
        "load-check",
        "record",
        "--title",
        "Bay 1",
        "--checked-on",
        "2027-01-04",
        "--total-load-kg",
        "10000",
        "--leg-count",
        "10",
        "--ground-bearing-kpa",
        "100",
        "--tie-duty-class",
        "medium",
        "--tie-count",
        "2",
        "--facade-area-m2",
        "100",
        "--wind-speed-ms",
        "20",
        "--solidity-bp",
        "5000",
        as_json=True,
    )
    assert code == 0
    check = json.loads(out)
    assert check["reference"] == "LDC-000001"
    assert check["overall_pass"] is True
    assert "disclaimer" in check
    code, out, _ = cli("load-check", "list")
    assert code == 0
    assert "LDC-000001" in out
    code, out, _ = cli("document", "load-check", str(check["id"]))
    assert code == 0
    assert "estimating" in out.lower()


def test_load_check_cli_errors(cli: CliRunner) -> None:
    cli("init")
    code, _out, err = cli(
        "load-check",
        "record",
        "--title",
        "Bad",
        "--checked-on",
        "2027-01-04",
        "--total-load-kg",
        "0",
        "--leg-count",
        "10",
        "--ground-bearing-kpa",
        "100",
        "--tie-duty-class",
        "medium",
        "--tie-count",
        "2",
        "--facade-area-m2",
        "100",
        "--wind-speed-ms",
        "20",
        "--solidity-bp",
        "5000",
    )
    assert code == 2
    assert "positive" in err
    code, _out, _err = cli("load-check", "show", "99")
    assert code == 1
