"""API: handover and supplier methods are registered and closed."""

from __future__ import annotations

from standfast.api_methods import METHODS


def test_handover_and_supplier_methods_registered() -> None:
    expected = {
        "handover.draft",
        "handover.list",
        "handover.get",
        "handover.issue",
        "handover.revoke",
        "handover.live",
        "handover.expiring",
        "handover.summary",
        "supplier.scorecard",
        "supplier.ranking",
        "supplier_review.open",
        "supplier_review.list",
        "supplier_review.get",
        "supplier_review.decide",
        "supplier_review.cancel",
        "supplier_review.summary",
        "supplier_review.ageing",
    }
    assert expected <= set(METHODS)
    assert len(METHODS) == 356


def test_handover_and_supplier_rpc_dispatch(db, actor) -> None:  # type: ignore[no-untyped-def]
    from tests.test_api import rpc

    from standfast.suppliers import create_supplier

    supplier = create_supplier(db, actor=actor, name="TubeCo")
    status, envelope = rpc(db, "supplier.scorecard", {"id": int(supplier["id"])})
    assert status == 200, envelope
    assert envelope["result"]["score_bp"] is None
    status, envelope = rpc(db, "handover.summary", {"as_of": "2026-12-05"})
    assert status == 200, envelope
    assert envelope["result"]["live"] == 0
    status, envelope = rpc(db, "supplier_review.ageing", {"as_of": "2026-12-05"})
    assert status == 200, envelope
    assert envelope["result"]["buckets"]["over_60"] == 0
