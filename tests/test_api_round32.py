"""API methods for lifecycle and contract profitability."""

from __future__ import annotations

from tests.test_api import rpc
from tests.test_contract_profitability import _seed

from standfast.api import list_methods
from standfast.catalogue import create_component
from standfast.store import Database

NAMES = (
    "lifecycle.record",
    "lifecycle.events",
    "lifecycle.get",
    "lifecycle.set_life",
    "lifecycle.age_profile",
    "lifecycle.remaining",
    "lifecycle.forecast",
    "lifecycle.summary",
    "contract.profitability",
    "contract.profitability_list",
    "contract.renewal",
    "contract.cohorts",
)


def test_round32_methods_registered() -> None:
    methods = {row["method"]: row for row in list_methods()}
    for name in NAMES:
        assert name in methods, name
    assert methods["lifecycle.record"]["mutating"] is True
    assert methods["lifecycle.age_profile"]["mutating"] is False
    assert methods["contract.profitability"]["mutating"] is False


def test_lifecycle_api(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=10,
        replacement_cost_cents=1_200,
    )
    status, envelope = rpc(
        db,
        "lifecycle.record",
        {
            "sku": "TUBE-48",
            "kind": "acquired",
            "quantity": 10,
            "occurred_on": "2016-01-01",
            "unit_cost_cents": 900,
        },
        actor=actor,
    )
    assert status == 200, envelope
    status, envelope = rpc(db, "lifecycle.set_life", {"sku": "TUBE-48", "years": 10}, actor=actor)
    assert status == 200, envelope
    status, envelope = rpc(db, "lifecycle.age_profile", {"as_of": "2026-06-01"}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["components"][0]["life_status"] == "past_expected_life"
    status, envelope = rpc(db, "lifecycle.summary", {"as_of": "2026-06-01"}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["past_expected_life_lines"] == 1


def test_contract_profitability_api(db: Database, actor: str) -> None:
    _seed(db)
    status, envelope = rpc(db, "contract.profitability", {"id": 1}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["margin_cents"] == 10_450
    status, envelope = rpc(db, "contract.renewal", {"id": 1, "as_of": "2026-06-01"}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["recommendation"] == "renegotiate"
    status, envelope = rpc(db, "contract.profitability_list", {}, actor=actor)
    assert status == 200, envelope
    assert envelope["result"]["contract_count"] == 1
    status, envelope = rpc(
        db,
        "contract.cohorts",
        {"cohort": "customer", "as_of": "2026-06-01"},
        actor=actor,
    )
    assert status == 200, envelope
    assert envelope["result"]["cohorts"][0]["cohort"] == "Acme"
