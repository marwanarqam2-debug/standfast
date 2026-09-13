"""Export entities for handover certificates and supplier reviews."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.data_export import export_json
from standfast.handover import create_handover_draft, issue_handover
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.inspections import record_inspection
from standfast.store import Database
from standfast.supplier_performance import open_supplier_review
from standfast.suppliers import create_supplier


def test_round38_entities_exported_deterministically(db: Database, actor: str) -> None:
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
    open_supplier_review(db, actor=actor, supplier_id=int(supplier["id"]))
    first = export_json(db, actor=actor)
    second = export_json(db, actor=actor)
    assert first["entities"] == second["entities"]
    assert first["counts"] == second["counts"]
    assert len(first["counts"]) == 173
    assert first["counts"]["handover_certificates"] == 1
    assert first["counts"]["supplier_review_cases"] == 1
    assert "audit_log" not in first["counts"]
