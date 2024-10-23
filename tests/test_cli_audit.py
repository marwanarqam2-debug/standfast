"""Audit analytics CLI through the entry point."""

from __future__ import annotations

import json


def seed_cli(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme", "--credit-limit", "1000")[0] == 0


def test_audit_analytics_commands(cli) -> None:
    seed_cli(cli)
    code, out, _err = cli("audit", "actors", as_json=True)
    assert code == 0
    actors = json.loads(out)
    assert actors[0]["mutations"] >= 1
    assert actors[0]["share_bp"] == 10_000
    code, out, _err = cli("audit", "heatmap", as_json=True)
    assert code == 0
    assert json.loads(out)["totals"]
    code, out, _err = cli("audit", "segregation", as_json=True)
    assert code == 0
    assert json.loads(out) == []
    code, out, _err = cli("audit", "dormant", "--as-of", "2026-03-02", as_json=True)
    assert code == 0
    assert json.loads(out)["cutoff"] == "2025-12-02"
    code, out, _err = cli("audit", "summary", "--as-of", "2026-03-02", as_json=True)
    assert code == 0
    summary = json.loads(out)
    assert summary["actors"] == 1
    assert summary["segregation_findings"] == 0


def test_audit_analytics_errors(cli) -> None:
    seed_cli(cli)
    code, _out, err = cli("audit", "actors", "--since", "2026-02-01", "--until", "2026-01-01")
    assert code == 2
    assert "since" in err
    code, _out, _err = cli("audit", "dormant", "--days", "0")
    assert code == 2
    code, out, _err = cli("audit", "actors", "--since", "2999-01-01", as_json=True)
    assert code == 0
    assert json.loads(out) == []
