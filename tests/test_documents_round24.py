"""Simulation summary document carries label and assumptions."""

from __future__ import annotations

import json
from datetime import date

from standfast.documents.simulation import simulation_summary_document
from standfast.simulation import create_scenario, run_scenario
from standfast.store import Database


def test_simulation_summary_document(db: Database, actor: str) -> None:
    scenario = create_scenario(db, actor=actor, name="Rise", price_change_bp=1000)
    run = run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=date(2026, 3, 2))
    document = simulation_summary_document(db, int(run["run_id"]))
    assert document["kind"] == "simulation_summary"
    text = json.dumps(document)
    assert "projection" in text
    assert "not a booking" in text


def test_simulation_summary_cli(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("scenario", "add", "--name", "Rise")[0] == 0
    assert cli("scenario", "run", "1", "--as-of", "2026-03-02")[0] == 0
    code, out, err = cli("document", "simulation-summary", "1")
    assert code == 0, err
    assert "projection" in out
    code, _out, _err = cli("document", "simulation-summary", "999")
    assert code == 1
