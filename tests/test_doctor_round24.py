"""Doctor simulation and audit-segregation checks (59 checks)."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component
from standfast.doctor import doctor_report
from standfast.simulation import create_scenario, run_scenario
from standfast.store import Database


def check(report: dict, name: str) -> dict:
    return next(c for c in report["checks"] if c["name"] == name)


def test_doctor_simulation_checks_clean(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1000,
    )
    scenario = create_scenario(db, actor=actor, name="Rise")
    run_scenario(db, actor=actor, scenario_id=int(scenario["id"]), as_of=date(2026, 3, 2))
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    assert check(report, "simulation_run_results")["status"] == "ok"
    assert check(report, "audit_segregation_enforced")["status"] == "ok"


def test_doctor_flags_unlabelled_run_and_segregation(db: Database, actor: str) -> None:
    scenario = create_scenario(db, actor=actor, name="Rise")
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO simulation_runs (scenario_id, as_of, result_json,"
            " created_by, created_at) VALUES (?, '2026-03-02', '{}', ?,"
            " '2026-03-02T00:00:00')",
            (int(scenario["id"]), actor),
        )
        for action in ("stocktake.submit", "stocktake.approve"):
            conn.execute(
                "INSERT INTO audit_log (actor, action, entity_type, entity_id,"
                " detail, created_at) VALUES ('alice', ?, 'stocktake', 7, '{}',"
                " '2026-01-01T00:00:00')",
                (action,),
            )
    report = doctor_report(db)
    assert check(report, "simulation_run_results")["problems"] == 1
    assert check(report, "audit_segregation_enforced")["problems"] == 1
    assert report["exit_code"] == 1
