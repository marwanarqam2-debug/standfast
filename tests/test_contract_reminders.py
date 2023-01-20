from __future__ import annotations

from datetime import date

from standfast.catalogue import create_customer
from standfast.contracts import activate_contract, create_contract
from standfast.notification_generators import run_contract_reminders
from standfast.notification_templates import install_default_templates
from standfast.store import Database


def test_contract_reminders_idempotent_stages(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme", email="ops@acme.example")
    contract = create_contract(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        title="Framework",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    activate_contract(db, actor=actor, contract_id=int(contract["id"]))
    install_default_templates(db, actor=actor)
    early = run_contract_reminders(db, actor=actor, as_of=date(2026, 6, 1))
    assert early["queued"] == 0
    # 25 days out: 90- and 30-day stages queue, 7-day does not.
    result = run_contract_reminders(db, actor=actor, as_of=date(2026, 12, 6))
    assert result["queued"] == 2
    again = run_contract_reminders(db, actor=actor, as_of=date(2026, 12, 6))
    assert again["queued"] == 0
    assert again["already_queued"] == 2
    final = run_contract_reminders(db, actor=actor, as_of=date(2026, 12, 28))
    assert final["queued"] == 1
