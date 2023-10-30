"""KPI CLI through the real entry point."""

from __future__ import annotations

import json

from tests.conftest import CliRunner
from tests.test_cli_intake import seed_cli


def test_kpi_cli_flow(cli: CliRunner) -> None:
    seed_cli(cli)
    code, out, _ = cli("kpi", "definitions", as_json=True)
    assert code == 0
    keys = [row["key"] for row in json.loads(out)]
    assert "utilisation_bp" in keys and "outstanding_cents" in keys

    code, out, _ = cli("kpi", "capture", "--as-of", "2026-02-01", as_json=True)
    assert code == 0
    snapshot = json.loads(out)
    assert snapshot["created"] is True
    assert snapshot["values"]["serviceable_stock"]["value"] == 500

    code, out, _ = cli("kpi", "capture-all", "--as-of", "2026-02-01", as_json=True)
    assert code == 0 and json.loads(out)["created"] is False

    code, out, _ = cli("kpi", "list", as_json=True)
    assert [row["as_of"] for row in json.loads(out)] == ["2026-02-01"]

    code, _, _ = cli("kpi", "threshold-set", "serviceable_stock", "--min", "1000")
    assert code == 0
    code, out, _ = cli("kpi", "alerts", as_json=True)
    assert code == 1
    assert json.loads(out)["alerts"][0]["breach"] == "below_min"
    code, out, _ = cli("report", "kpi-alerts", as_json=True)
    assert code == 1

    code, _, _ = cli("kpi", "threshold-clear", "serviceable_stock")
    assert code == 0
    code, out, _ = cli("report", "kpi-trend", "--key", "serviceable_stock", as_json=True)
    assert code == 0
    assert json.loads(out)["trends"][0]["last"]["value"] == 500


def test_kpi_cli_errors(cli: CliRunner) -> None:
    seed_cli(cli)
    code, _, err = cli("kpi", "show")
    assert code == 1 and "kpi_snapshot_missing" in err
    code, _, err = cli("kpi", "threshold-set", "bogus", "--min", "1")
    assert code == 1 and "kpi_unknown" in err
    code, _, err = cli("kpi", "threshold-set", "units_out")
    assert code == 2 and "kpi_threshold_empty" in err
