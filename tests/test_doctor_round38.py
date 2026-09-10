"""Doctor coherence checks for handover and supplier reviews."""

from __future__ import annotations

from standfast.doctor import doctor_report
from standfast.store import Database
from standfast.supplier_performance import open_supplier_review
from standfast.suppliers import create_supplier


def test_doctor_flags_incoherent_review_and_rejects(db: Database, actor: str) -> None:
    supplier = create_supplier(db, actor=actor, name="TubeCo")
    case = open_supplier_review(db, actor=actor, supplier_id=int(supplier["id"]))
    clean = {c["name"]: c for c in doctor_report(db)["checks"]}
    assert clean["supplier_review_coherence"]["problems"] == 0
    assert clean["handover_coherence"]["problems"] == 0
    # Corrupt behind the service: a second open review for the
    # same supplier, which the service and schema normally refuse
    # only at the service layer.
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO supplier_review_cases"
            " (reference, supplier_id, status, opened_on, opened_by, created_at)"
            " VALUES ('SREV-999999', ?, 'open', '2026-01-01', 'sam', '2026-01-01')",
            (int(supplier["id"]),),
        )
    dirty = {c["name"]: c for c in doctor_report(db)["checks"]}
    assert dirty["supplier_review_coherence"]["problems"] >= 1
    assert case["reference"] == "SREV-000001"
