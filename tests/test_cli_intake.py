"""Intake CLI through the real entry point: text, JSON, exit codes."""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import CliRunner


def seed_cli(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme Scaffolding")[0] == 0
    code, _, err = cli(
        "component",
        "add",
        "--sku",
        "TUBE-48",
        "--name",
        "Steel tube",
        "--category",
        "tube",
        "--stock",
        "500",
        "--weekly-rate",
        "2.00",
    )
    assert code == 0, err


def write_orders(tmp_path: Path) -> Path:
    path = tmp_path / "orders.json"
    path.write_text(
        json.dumps(
            {
                "orders": [
                    {
                        "idempotency_key": "EDI-1",
                        "kind": "hire",
                        "customer_id": 1,
                        "start_date": "2026-02-01",
                        "end_date": "2026-02-15",
                        "lines": [{"sku": "TUBE-48", "quantity": 100}],
                    },
                    {
                        "idempotency_key": "EDI-2",
                        "kind": "hire",
                        "customer_id": 999,
                        "start_date": "2026-02-01",
                        "end_date": "2026-02-15",
                        "lines": [{"sku": "TUBE-48", "quantity": 5}],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


def test_intake_cli_flow(cli: CliRunner, tmp_path: Path) -> None:
    seed_cli(cli)
    path = write_orders(tmp_path)
    code, out, _ = cli("intake", "import", str(path), "--source", "acme-edi", as_json=True)
    assert code == 1  # one invalid order: partial answer
    report = json.loads(out)
    assert report["reference"] == "INB-000001"
    assert report["valid_count"] == 1 and report["invalid_count"] == 1

    code, out, _ = cli("intake", "orders", "--status", "pending", as_json=True)
    assert code == 0 and json.loads(out)[0]["idempotency_key"] == "EDI-1"

    code, out, _ = cli("intake", "accept", "1", as_json=True)
    assert code == 0
    accepted = json.loads(out)
    assert accepted["status"] == "accepted" and accepted["hire_reference"] == "SF-000001"

    code, out, _ = cli("report", "intake-summary", as_json=True)
    assert code == 0 and json.loads(out)["by_status"]["accepted"] == 1
    code, out, _ = cli("report", "intake-ageing")
    assert code == 0 and "pending" in out


def test_intake_cli_dry_run_and_errors(cli: CliRunner, tmp_path: Path) -> None:
    seed_cli(cli)
    path = write_orders(tmp_path)
    code, out, _ = cli(
        "intake", "import", str(path), "--source", "acme-edi", "--dry-run", as_json=True
    )
    assert code == 1 and json.loads(out)["dry_run"] is True
    code, out, _ = cli("intake", "batches", as_json=True)
    assert json.loads(out) == []

    code, _, err = cli("intake", "import", str(tmp_path / "missing.json"), "--source", "x")
    assert code == 2 and "intake_file_unreadable" in err
    weird = tmp_path / "orders.txt"
    weird.write_text("{}", encoding="utf-8")
    code, _, err = cli("intake", "import", str(weird), "--source", "x")
    assert code == 2 and "intake_format_invalid" in err
    code, _, err = cli("intake", "order", "42")
    assert code == 1 and "intake_order_not_found" in err
