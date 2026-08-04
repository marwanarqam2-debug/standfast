"""Record-only handover and supplier-review reminders."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.handover import create_handover_draft, issue_handover
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.inspections import record_inspection
from standfast.notification_handover import (
    run_handover_reminders,
    run_supplier_review_reminders,
)
from standfast.notification_templates import install_default_templates
from standfast.notifications import list_notifications
from standfast.settings import set_setting
from standfast.store import Database
from standfast.supplier_performance import open_supplier_review
from standfast.suppliers import create_supplier


def test_handover_and_review_reminders_queue_once(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=100)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 1),
        expected_end_date=date(2027, 2, 1),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    record_inspection(
        db, actor=actor, hire_id=int(hire["id"]), inspected_on=date(2026, 12, 2), result="pass"
    )
    draft = create_handover_draft(db, actor=actor, hire_id=int(hire["id"]))
    issue_handover(
        db,
        actor=actor,
        certificate_id=int(draft["id"]),
        issuer_name="Sam Scaffolder",
        issuer_role="supervisor",
        receiver_name="Rita Client",
        receiver_role="site_manager",
        issued_on=date(2026, 12, 3),
    )
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    open_supplier_review(
        db, actor=actor, supplier_id=int(supplier["id"]), opened_on=date(2026, 1, 1)
    )
    first = run_handover_reminders(db, actor=actor, as_of=date(2026, 12, 5))
    assert first["queued"] == 1
    again = run_handover_reminders(db, actor=actor, as_of=date(2026, 12, 6))
    assert again["queued"] == 0
    review = run_supplier_review_reminders(db, actor=actor, as_of=date(2026, 12, 5))
    assert review["queued"] == 1
    codes = {row["template_code"] for row in list_notifications(db)}
    assert codes == {"handover_expiring", "supplier_review_open"}
