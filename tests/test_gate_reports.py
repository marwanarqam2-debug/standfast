"""Gate overstays/summary and CLI flow."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime

from tests.test_gate import seed_yard

from standfast.gate import record_entry, record_exit
from standfast.gate_reports import gate_summary, overstay_report
from standfast.store import Database

CliRunner = Callable[..., tuple[int, str, str]]


def test_overstay_and_summary(db: Database) -> None:
    yard_id = seed_yard(db)
    record_entry(
        db,
        actor="sam",
        yard_id=yard_id,
        kind="vehicle",
        subject_name="SF-1",
        entered_at=datetime(2026, 2, 1, 6, 0),
        purpose="delivery",
    )
    short = record_entry(
        db,
        actor="sam",
        yard_id=yard_id,
        kind="visitor",
        subject_name="Jo",
        entered_at=datetime(2026, 2, 1, 9, 0),
    )
    record_exit(
        db,
        actor="sam",
        movement_id=int(short["id"]),
        exited_at=datetime(2026, 2, 1, 10, 0),
    )
    overstays = overstay_report(db, as_of=datetime(2026, 2, 2, 7, 0))
    assert len(overstays) == 1
    assert overstays[0]["subject_name"] == "SF-1"
    assert overstays[0]["still_on_site"] is True
    assert overstays[0]["dwell_minutes"] == 25 * 60
    summary = gate_summary(db)
    assert summary["movements"] == 2
    assert summary["still_on_site"] == 1
    assert summary["average_dwell_minutes"] == 60


def test_gate_cli(cli: CliRunner) -> None:
    assert cli("init")[0] == 0
    code, out, err = cli("yard", "add", "--name", "North Yard", as_json=True)
    assert code == 0, err
    yard_id = json.loads(out)["id"]
    code, out, err = cli(
        "gate",
        "enter",
        "--yard-id",
        str(yard_id),
        "--kind",
        "visitor",
        "--subject",
        "Jo Inspector",
        "--at",
        "2026-02-01T09:00",
        "--purpose",
        "inspection",
        as_json=True,
    )
    assert code == 0, err
    movement_id = json.loads(out)["id"]
    code, out, err = cli("gate", "on-site", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, _, err = cli("gate", "exit", str(movement_id), "--at", "2026-02-01T10:00")
    assert code == 0, err
    code, out, err = cli("report", "gate-summary", as_json=True)
    assert code == 0 and json.loads(out)["movements"] == 1
