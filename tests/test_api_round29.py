"""API methods for programmes, waivers and load checks."""

from __future__ import annotations

from tests.test_api import rpc

from standfast.api import list_methods
from standfast.catalogue import create_customer
from standfast.store import Database


def test_round29_methods_registered() -> None:
    methods = {row["method"]: row for row in list_methods()}
    for name in (
        "programme.create",
        "programme.critical_path",
        "programme.slippage",
        "waiver.attach",
        "waiver.claim",
        "waiver.income",
        "load_check.record",
        "load_check.get",
    ):
        assert name in methods
    assert methods["programme.create"]["mutating"] is True
    assert methods["programme.list"]["mutating"] is False
    assert methods["load_check.record"]["mutating"] is True


def test_programme_and_load_check_via_api(db: Database, actor: str) -> None:
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    status, envelope = rpc(
        db,
        "programme.create",
        {
            "customer_id": customer_id,
            "title": "Rollout",
            "starts_on": "2027-01-04",
            "target_end_on": "2027-01-31",
        },
        actor=actor,
    )
    assert status == 200, envelope
    programme_id = envelope["result"]["id"]
    status, envelope = rpc(
        db,
        "programme.phase_add",
        {
            "programme_id": programme_id,
            "name": "Erect",
            "planned_start_on": "2027-01-04",
            "duration_days": 5,
        },
        actor=actor,
    )
    assert status == 200, envelope
    status, envelope = rpc(db, "programme.critical_path", {"id": programme_id}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["earliest_finish_on"] == "2027-01-08"
    status, envelope = rpc(
        db,
        "load_check.record",
        {
            "title": "Bay 1",
            "checked_on": "2027-01-04",
            "total_load_kg": "10000",
            "leg_count": 10,
            "ground_bearing_kpa": "100",
            "tie_duty_class": "medium",
            "tie_count": 2,
            "facade_area_m2": "100",
            "wind_speed_ms": "20",
            "solidity_bp": 5000,
        },
        actor=actor,
    )
    assert status == 200, envelope
    assert envelope["result"]["overall_pass"] is True
    status, envelope = rpc(db, "waiver.income", {}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["totals"]["premium_cents"] == 0
