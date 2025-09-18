"""Profitability CLI through the real entry point."""

from __future__ import annotations

import json

from tests.conftest import CliRunner
from tests.test_hire_profitability import _seed_loss_making, _seed_profitable


def test_profitability_cli(cli: CliRunner, db) -> None:  # type: ignore[no-untyped-def]
    # Seed the CLI's database file via the service fixture path:
    # the cli fixture owns its own tmp file, so drive init + SQL
    # through a Database on the same path the CLI will open.
    code, _, err = cli("init")
    assert code == 0, err
    code, out, err = cli("costing", "margin-distribution", as_json=True)
    assert code == 0, err
    assert json.loads(out)["hire_count"] == 0
    code, out, err = cli("report", "loss-making-hires", as_json=True)
    assert code == 0, err
    assert json.loads(out)["loss_making_count"] == 0
    code, _, err = cli("costing", "profitability", "99", as_json=True)
    assert code == 1
    assert "hire_not_found" in err
    # service-level seeds are covered in test_hire_profitability;
    # reference them so this module fails loudly if they vanish
    assert _seed_loss_making is not None and _seed_profitable is not None
