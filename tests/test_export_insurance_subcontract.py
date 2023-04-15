"""Export and metrics cover insurance, subcontractors, cross-hire."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_component
from standfast.cross_hire import create_cross_hire, receive_cross_hire
from standfast.data_export import export_json
from standfast.insurance import create_policy
from standfast.insurance_claims import notify_claim
from standfast.store import Database
from standfast.subcontractors import create_subcontractor


def seed(db: Database, actor: str) -> None:
    policy = create_policy(
        db,
        actor=actor,
        kind="plant",
        insurer="Acme Mutual",
        policy_number="PN-1",
        cover_limit_cents=100_000,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    notify_claim(
        db,
        actor=actor,
        policy_id=int(policy["id"]),
        occurred_on=date(2026, 3, 1),
        notified_on=date(2026, 3, 4),
        description="damage",
        amount_claimed_cents=25_000,
    )
    create_subcontractor(
        db,
        actor=actor,
        name="Acme Scaffolds",
        trade="erect",
        insurance_expires_on=date(2026, 12, 31),
    )
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=5,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    order = create_cross_hire(
        db,
        actor=actor,
        supplier_name="Rival Hire Co",
        sku="TUBE-48",
        quantity=10,
        weekly_rate_cents=600,
        period_from=date(2026, 2, 2),
        period_to=date(2026, 2, 16),
    )
    receive_cross_hire(
        db,
        actor=actor,
        order_id=int(order["id"]),
        quantity=10,
        received_on=date(2026, 2, 2),
    )


def test_export_includes_new_entities(db: Database, actor: str) -> None:
    seed(db, actor)
    entities = export_json(db, actor=actor)["entities"]
    assert entities["insurance_policies"][0]["claims"][0]["reference"] == "CLM-000001"
    assert entities["subcontractors"][0]["reference"] == "SUB-000001"
    assert entities["cross_hire_orders"][0]["reference"] == "XHO-000001"


def test_metrics_sections(db: Database, actor: str) -> None:
    seed(db, actor)
    metrics = collect_metrics(db, as_of=date(2026, 6, 1))
    assert metrics["insurance"]["policies_in_force"] == 1
    assert metrics["insurance"]["open_claimed_cents"] == 25_000
    assert metrics["subcontractors"]["total"] == 1
    assert metrics["subcontractors"]["insurance_not_current"] == 0
    assert metrics["cross_hire"]["units_on_hand"] == 10
    later = collect_metrics(db, as_of=date(2027, 2, 1))
    assert later["insurance"]["kinds_lapsed"] == 1
    assert later["cross_hire"]["units_overdue"] == 10
