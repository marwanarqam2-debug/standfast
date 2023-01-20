from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.assets import create_asset, run_depreciation
from standfast.catalogue import create_customer
from standfast.contracts import activate_contract, create_contract, set_rebate_tier
from standfast.data_export import export_csv, export_json
from standfast.store import Database


def seed(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    contract = create_contract(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        title="Framework",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
        committed_min_spend_cents=100_000,
    )
    set_rebate_tier(
        db,
        actor=actor,
        contract_id=int(contract["id"]),
        threshold_cents=10_000,
        rebate_basis_points=200,
    )
    activate_contract(db, actor=actor, contract_id=int(contract["id"]))
    create_asset(
        db,
        actor=actor,
        kind="equipment",
        name="Forklift",
        acquired_on=date(2026, 1, 15),
        cost_cents=120_000,
        residual_cents=12_000,
        life_months=12,
    )
    run_depreciation(db, actor=actor, period="2026-02")


def test_export_includes_contracts_and_assets(db: Database, actor: str) -> None:
    seed(db, actor)
    envelope = export_json(db, actor=actor)
    entities = envelope["entities"]
    assert entities["contracts"][0]["reference"] == "FC-000001"
    assert entities["contracts"][0]["rebate_tiers"][0]["rebate_basis_points"] == 200
    assert entities["assets"][0]["entries"][0]["amount_cents"] == 9_000
    assert envelope["counts"]["contracts"] == 1
    csv_export = export_csv(db, actor=actor, entity="assets")
    assert "FA-000001" in csv_export["content"]


def test_metrics_contracts_and_assets(db: Database, actor: str) -> None:
    seed(db, actor)
    metrics = collect_metrics(db, as_of=date(2026, 3, 1))
    assert metrics["contracts"]["by_status"]["active"] == 1
    assert metrics["contracts"]["committed_min_spend_cents"] == 100_000
    assert metrics["contracts"]["call_offs"]["total"] == 0
    assert metrics["assets"]["book_value_cents"] == 111_000
    assert metrics["schema_version"] >= 15
