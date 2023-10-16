"""Environment CLI flow."""

from __future__ import annotations

import json
from collections.abc import Callable

CliRunner = Callable[..., tuple[int, str, str]]


def test_environment_cli(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    code, _, err = cli(
        "environment",
        "stream-add",
        "--code",
        "TIMBER",
        "--name",
        "Timber offcuts",
        "--category",
        "timber",
        "--recyclable",
    )
    assert code == 0, err
    code, out, err = cli(
        "environment",
        "consign",
        "--stream",
        "TIMBER",
        "--carrier",
        "GreenHaul",
        "--destination",
        "City Recycling",
        "--destination-type",
        "recycling",
        "--weight-kg",
        "1250.5",
        "--on",
        "2026-02-01",
        "--cost",
        "45.00",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["weight_grams"] == 1_250_500
    code, out, err = cli("report", "waste-summary", as_json=True)
    assert code == 0, err
    assert json.loads(out)["diversion_rate_bp"] == 10_000
    code, out, err = cli("report", "carbon", as_json=True)
    assert code == 0, err
    assert json.loads(out)["estimate"] is True
    code, _, _ = cli(
        "environment",
        "consign",
        "--stream",
        "TIMBER",
        "--carrier",
        "GreenHaul",
        "--destination",
        "X",
        "--destination-type",
        "recycling",
        "--weight-kg",
        "1.0001",
    )
    assert code == 2
